"""A notebook under review. Its file's lines stay where they are, since comments go to them; those of a cell's source read as
they were typed. Its results may be hidden, and it is said: any other line that changed shows as it is in the file, so that a
notebook written to fool a reader does not. Pure."""

from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.core.notebook import Notebook, is_notebook, read
from candide.core.notebook_pairs import moved, said_of_move
from candide.core.notebook_places import Cell, all_cells
from candide.plugins.changed_files import PullFile, PullHunk

_NOTHING = re.compile(r'\s*(?:"(?:source|outputs)": \[|"(?:source|outputs)": \[\]|"metadata": \{\}|[\[\]{}]*),?\s*$')  # says nothing by itself
_KIND = {"code": "", "markdown": " (text)", "raw": " (raw)"}
_RESULTS = {"outputs", "execution_count", "id"}


@dataclass(frozen=True)
class Reading:
    file: PullFile  # its text, and the lines it lost, as they read; each change begins at a line that shows
    only: dict[int, str]  # the changes, by index, that show nothing: whose results or number they are
    cells: tuple[tuple[int, int, str], ...]  # of each: the first line of its source, from 0, how many, and what it is
    also: frozenset[int]  # lines beside the sources that show
    language: str  # of its cells with code
    code: tuple[tuple[int, int], ...]  # of each cell with code, as in `cells`
    results: tuple[tuple[int, int], ...]  # where results changed that do not show: the lines, from the first to before the last


class _Lines:
    def __init__(self, text: str):
        self.all = text.split("\n")
        self._begins = [0]
        for line in self.all:
            self._begins.append(self._begins[-1] + len(line) + 1)

    def at(self, offset: int) -> int:
        return bisect.bisect_right(self._begins, offset) - 1

    def alone(self, first: int, last: int, before: str = "") -> range | None:
        """The lines from one offset to another, when nothing else but `before` is on them."""
        lines = range(self.at(first), self.at(last) + 1)
        ahead = self.all[lines[0]][: first - self._begins[lines[0]]]
        after = self.all[lines[-1]][last - self._begins[lines[-1]] :]
        return lines if ahead.strip() == before and after.strip() in ("", ",") else None


class _Book:
    """One version of the file, line by line. ValueError when a line of a cell does not have a line of its own."""

    def __init__(self, text: str):
        self.read: Notebook = read(text.encode())
        self.lines = _Lines(text)
        self.shown = list(self.lines.all)  # as they read
        self.cells: list[tuple[int, int, str]] = []
        self.code: list[tuple[int, int]] = []
        self.kinds: dict[int, range] = {}  # the line that says the kind of a cell alone, and the lines of that cell
        self.results: list[range] = []
        self.whole: list[tuple[range, int]] = []  # the lines of a cell, and its number
        self._named: dict[int, int] = {}  # the place in `cells` of a cell, by its number
        for number, cell in enumerate(all_cells(text), 1):
            self._take(number, cell, text)
        self.sources = {line for first, count, _ in self.cells for line in range(first, first + count)}
        self.in_results = {line for rows in self.results for line in rows}

    def _take(self, number: int, cell: Cell, text: str) -> None:
        rows = [self.lines.alone(start - 1, end + 1) for start, end in cell.strings]
        words = [_typed(text[start - 1 : end + 1]) for start, end in cell.strings]
        if None in rows or None in words:
            raise ValueError("lines that are not those of its cells")
        for (row,), word in zip(rows, words):
            self.shown[row] = word
        if rows:
            self._named[number] = len(self.cells)
            self.code += [(rows[0][0], len(rows))] if cell.kind == "code" else []
            self.cells.append((rows[0][0], len(rows), f"Cell {number}{_KIND.get(cell.kind, f' ({cell.kind})')}"))
        # its braces left out: a diff may take those of the cell beside it
        whole = range(min(self.lines.at(begin) for _, begin, _ in cell.members), max(self.lines.at(end - 1) for *_, end in cell.members) + 1)
        self.whole.append((whole, number))
        for name, begin, end in cell.members:
            own = self.lines.alone(begin, end, f'"{name}":') if name in _RESULTS or name == "cell_type" else None
            if own is not None and name == "cell_type":
                self.kinds[own[0]] = whole
            elif own is not None:
                self.results.append(own)

    def within(self, changes: list[range]) -> list[int]:
        """The places, from 0, of the cells that are in one of them as a whole."""
        return [number - 1 for whole, number in self.whole if any(whole[0] >= rows.start and whole[-1] < rows.stop for rows in changes)]

    def say(self, place: int, more: str) -> None:
        """After the name of a cell, when it has lines."""
        if (at := self._named.get(place + 1)) is not None:
            first, count, name = self.cells[at]
            self.cells[at] = first, count, f"{name}{more}"

    def plain(self, changed: range) -> list[int]:
        """Of the lines that changed, those that show beside the sources: no result, nothing that says nothing, nor the
        kind of a cell that changed as a whole, which its name says."""
        said = {line for line, own in self.kinds.items() if own[0] >= changed.start and own[-1] < changed.stop}
        return [line for line in changed if line not in self.sources | self.in_results | said and not _NOTHING.match(self.lines.all[line])]

    def whose(self, changed: range) -> str:
        """The cells some lines are in."""
        around = range(changed.start, max(changed.stop, changed.start + 1))
        numbers = [number for whole, number in self.whole if _meet(whole, around)]
        if not numbers:
            return "the notebook"
        return f"cell {numbers[0]}" if len(numbers) == 1 else f"cells {numbers[0]} to {numbers[-1]}"

    def results_in(self, changed: range) -> list[tuple[int, int]]:
        """Without the numbers of runs, and the results that are none."""
        return [(max(rows[0], changed.start), min(rows[-1] + 1, changed.stop)) for rows in self.results if len(rows) > 1 and _meet(rows, changed)]


def reading_of(file: PullFile) -> Reading | None:
    """None for what is no notebook, or does not have each line of its cells on one of its own: it is read as it is."""
    if not is_notebook(file.path) or file.text is None:
        return None
    if not file.text:
        return _gone(file)
    try:
        now = _Book(file.text)
    except (ValueError, RecursionError):
        return None
    try:
        before = _Book(_text_before(file))
    except (ValueError, RecursionError):
        before = None  # its lines show as they were
    if before is not None:
        _say_moved(before, now, file.hunks)
    changes, only, also, results = [], {}, set(), []
    for index, hunk in enumerate(file.hunks):
        new, old = _lines_of(hunk.new_start, hunk.new_count), _lines_of(hunk.old_start, hunk.old_count)
        others = now.plain(new)
        removed = _lost(before, old) if before is not None else hunk.removed
        there = now.results_in(new) + ([(new.start, new.start + 1)] if before is not None and before.results_in(old) else [])
        if removed or others or not now.sources.isdisjoint(new):
            changes.append((new, replace(hunk, removed=tuple(removed))))
            also.update(others)
            results += there
        else:
            only[index] = now.whose(new)
            changes.append((new, replace(hunk, removed=())))
            results.append((new.start, max(new.stop, new.start + 1)))
    shown = sorted(now.sources | also)
    hunks = tuple(_from_what_shows(new, hunk, shown, len(now.shown) - 1) for new, hunk in changes)
    also.update(_anchor(hunk) for index, hunk in enumerate(hunks) if index not in only)  # its last line stands for the end
    return Reading(replace(file, text="\n".join(now.shown), hunks=hunks), only, tuple(now.cells), frozenset(also), now.read.language, tuple(now.code), tuple(results))


def _gone(file: PullFile) -> Reading | None:
    """A file that is empty now, or deleted: the cells it had."""
    text = _text_before(file)
    try:
        before = _Book(text)
    except (ValueError, RecursionError):
        return None
    hunks = tuple(replace(hunk, removed=tuple(_lost(before, _lines_of(hunk.old_start, hunk.old_count), plain=False))) for hunk in file.hunks)
    return Reading(replace(file, hunks=hunks), {}, (), frozenset({0}), before.read.language, (), ())


def _say_moved(before: _Book, now: _Book, hunks: tuple[PullHunk, ...]) -> None:
    """Of a cell that is gone in one change and is there in another."""
    gone = before.within([_lines_of(hunk.old_start, hunk.old_count) for hunk in hunks])
    come = now.within([_lines_of(hunk.new_start, hunk.new_count) for hunk in hunks])
    for pair in moved(before.read.cells, now.read.cells, gone, come):
        old_words, new_words = said_of_move(before.read.cells, now.read.cells, pair)
        before.say(pair.old, old_words)
        now.say(pair.new, new_words)


def without_results(reading: Reading) -> PullFile:
    """Without the changes that show nothing."""
    return replace(reading.file, hunks=tuple(hunk for index, hunk in enumerate(reading.file.hunks) if index not in reading.only))


def _from_what_shows(new: range, hunk: PullHunk, shown: list[int], last: int) -> PullHunk:
    """From its first line that shows, or before the next one: a change is not told in the middle of what is hidden."""
    at = bisect.bisect_left(shown, new.start)
    first = shown[at] if at < len(shown) else last
    count = max(new.stop - first, 0)
    return replace(hunk, new_start=first + (count > 0), new_count=count)


def _anchor(hunk: PullHunk) -> int:
    return hunk.new_start - 1 if hunk.new_count else hunk.new_start


def _lines_of(start: int, count: int) -> range:
    """Of one side of a change, from 0."""
    first = start - 1 if count else start
    return range(first, first + count)


def _text_before(file: PullFile) -> str:
    lines = (file.text or "").split("\n")
    for hunk in sorted(file.hunks, key=lambda hunk: hunk.new_start, reverse=True):
        new = _lines_of(hunk.new_start, hunk.new_count)
        lines[new.start : new.stop] = hunk.removed
    return "\n".join(lines)


def _lost(before: _Book, old: range, plain: bool = True) -> list[str]:
    """The lines that are gone, as they read, under a line for each cell that is gone as a whole. `plain`: with those beside
    the sources that say something."""
    shown = (set(before.plain(old)) if plain else set()) | (before.sources & set(old))
    names = {
        first: f"# %%{name.partition(' ')[2].lstrip('0123456789')}"
        for first, _, name in before.cells
        if any(own[0] >= old.start and own[-1] < old.stop and first in own for own in before.kinds.values())
    }
    return [line for at in sorted(shown) for line in ([names[at]] if at in names else []) + [before.shown[at]]]


def _meet(one: range, other: range) -> bool:
    return one.start < other.stop and other.start < one.stop


def folds_of_cells(reading: Reading, folds: Iterable[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """`folds`, the lines hidden as for any file, with what is beside the cells: each says the cell that follows."""
    count = (reading.file.text or "").count("\n") + 1
    sources = {line for first, lines, _ in reading.cells for line in range(first, first + lines)}
    far = {line for first, lines, _ in folds for line in range(first, first + lines)}
    shown = sorted((sources - far) | reading.also)
    if not shown:
        return [(0, count, f"{len(reading.cells)} cells{_more(reading, 0, count, sources)}")]
    found, at = [], 0
    for line in [*shown, count]:
        if line > at:
            name = next((name for first, lines, name in reading.cells if line < first + lines), "The end") if line < count else "The end"
            found.append((at, line - at, f"{name}{_more(reading, at, line, sources)}"))
        at = line + 1
    return found


def _more(reading: Reading, first: int, end: int, sources: set[int]) -> str:
    hidden = sum(line in sources for line in range(first, end))
    results = any(begin < end and first < last for begin, last in reading.results)
    return f"{f', after {hidden} unchanged line' + 's' * (hidden > 1) if hidden else ''}{'; results changed' if results else ''}"


def _typed(string: str) -> str | None:
    """A line of a source, without its end; None when it holds more than one."""
    words = json.loads(string)
    words = words[:-1] if words.endswith("\n") else words
    return None if "\n" in words or "\r" in words else words
