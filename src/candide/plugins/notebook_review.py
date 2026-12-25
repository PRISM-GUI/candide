"""A notebook under review. Its file's lines stay where they are, since comments go to them; those of a cell's source read as
they were typed. Its results may be hidden, and it is said: any other line that changed shows as it is in the file, so that a
notebook written to fool a reader does not. Pure."""

from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.core.notebook import is_notebook
from candide.core.notebook_places import Cell, all_cells
from candide.plugins.changed_files import PullFile, PullHunk

_STRING = re.compile(r'\s*("(?:[^"\\]|\\.)*"),?\s*$')  # a line of the file that is one of a list
_KEY = re.compile(r'(\s*)"(\w+)": (.*?),?\s*$')
_NOTHING = re.compile(r'\s*(?:"(?:source|outputs)": \[|"(?:source|outputs)": \[\]|"metadata": \{\}|[\[\]{}]*),?\s*$')  # says nothing by itself
_KIND = {"code": "", "markdown": " (text)", "raw": " (raw)"}
_RESULTS = {"outputs", "execution_count", "id"}


@dataclass(frozen=True)
class Reading:
    file: PullFile  # its text, and the lines it lost, as they read; without the changes of results alone
    cells: tuple[tuple[int, int, str], ...]  # of each: the first line of its source, from 0, how many, and what it is
    also: frozenset[int]  # lines beside the sources that show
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

    def member(self, name: str, begin: int, end: int) -> range | None:
        """Those of a member of an object and its value, when nothing else is on them."""
        return self.alone(begin, end, f'"{name}":')


def reading_of(file: PullFile) -> Reading | None:
    """None for what is no notebook, or does not have each line of its cells on one of its own: it is read as it is."""
    if not is_notebook(file.path) or not file.text:
        return None
    try:
        places = all_cells(file.text)
    except (ValueError, RecursionError):
        return None
    lines = _Lines(file.text)
    shown, cells = list(lines.all), []
    for number, cell in enumerate(places, 1):
        rows = [lines.alone(start - 1, end + 1) for start, end in cell.strings]
        words = [_typed(file.text[start - 1 : end + 1]) for start, end in cell.strings]
        if None in rows or None in words:
            return None
        for (row,), word in zip(rows, words):
            shown[row] = word
        if rows:
            cells.append((rows[0][0], len(rows), f"Cell {number}{_KIND.get(cell.kind, f' ({cell.kind})')}"))
    hunks, also, results = _sorted_out(file.hunks, lines, places, cells)
    return Reading(replace(file, text="\n".join(shown), hunks=tuple(hunks)), tuple(cells), frozenset(also), tuple(results))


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


def _sorted_out(
    hunks: Iterable[PullHunk], lines: _Lines, places: list[Cell], cells: list[tuple[int, int, str]]
) -> tuple[list[PullHunk], set[int], list[tuple[int, int]]]:
    """The changes to show, with the lines they lost as they were typed; the lines to show beside the sources; where
    results changed that do not show."""
    sources = {line for first, count, _ in cells for line in range(first, first + count)}
    results = [rows for cell in places for name, begin, end in cell.members if name in _RESULTS and (rows := lines.member(name, begin, end)) is not None]
    in_results = {line for rows in results for line in rows}
    kept, also, hidden = [], set(), []
    for hunk in hunks:
        first = hunk.new_start - 1 if hunk.new_count else hunk.new_start
        new = range(first, first + hunk.new_count)
        others = {line for line in new if line not in sources | in_results and not _NOTHING.match(lines.all[line])} - _new_kinds(new, lines, places)
        inside = next((rows for rows in results if rows[0] < first <= rows[-1]), None)
        where = "source" if {first - 1, first} & sources else "outputs" if inside else ""
        removed, skipped = _removed(hunk.removed, where, _indent(lines.all[inside[0]]) if inside else None)
        if removed or others or not sources.isdisjoint(new):
            kept.append(replace(hunk, removed=removed))
            also |= others
            hidden += [(max(rows[0], first), min(rows[-1] + 1, new.stop)) for rows in results if len(rows) > 1 and rows[0] < new.stop and first <= rows[-1]]
            hidden += [(first, first + 1)] if skipped else []
        else:
            hidden.append((first, max(new.stop, first + 1)))
    return kept, also, hidden


def _new_kinds(new: range, lines: _Lines, places: list[Cell]) -> set[int]:
    """The lines with the kind of a cell that is wholly new: its name says it."""
    found: set[int] = set()
    for cell in places:
        if lines.at(cell.whole[0]) >= new.start and lines.at(cell.whole[1] - 1) < new.stop:
            found.update(line for name, begin, end in cell.members if name == "cell_type" for line in lines.member(name, begin, end) or ())
    return found


def _removed(lines: Iterable[str], where: str, ends: str | None) -> tuple[tuple[str, ...], bool]:
    """Those to show: of a source, as typed, under a line for each cell that is gone; of anything else but results, as they
    were in the file. And whether results were among them. `where`: the list that the first is in, "source", "outputs" or
    "", and what stands before the line that ends it, when that is known."""
    shown, skipped = [], False
    kind = ""  # of a cell whose source did not come yet
    for line in lines:
        key = _KEY.match(line)
        if key is not None and key[2] in ("source", "outputs") and key[3] == "[":
            where, ends = key[2], key[1]
        elif where and (line.strip() in ("]", "],") if ends is None else line.rstrip(",") == f"{ends}]"):
            where, ends = "", None
        elif where == "source" and (string := _STRING.match(line)) is not None:
            shown += [f"# %%{_KIND.get(kind, '')}"] if kind else []
            shown.append(_typed_or(line, string[1]))
            kind = ""
        elif where == "outputs":
            skipped = True
        elif key is not None and key[2] == "cell_type":
            kind = key[3].strip('"')
        elif not _NOTHING.match(line) and not (key is not None and key[2] in _RESULTS):
            shown.append(line)
    if kind:
        shown.append(f'"cell_type": "{kind}"')
    return tuple(shown), skipped


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _typed_or(line: str, string: str) -> str:
    try:
        words = _typed(string)
    except ValueError:
        return line
    return line if words is None else words
