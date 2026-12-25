"""A notebook under review: its file's lines stay where they are, since comments go to them, but those of a cell's source read
as they were typed, and the others are told apart, to be hidden. Pure."""

from __future__ import annotations

import bisect
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

from candide.core.notebook import is_notebook
from candide.core.notebook_places import all_cells
from candide.plugins.changed_files import PullFile, PullHunk

_STRING = re.compile(r'\s*("(?:[^"\\]|\\.)*"),?\s*$')  # a line of the file that is one of a list
_KEY = re.compile(r'\s*"(\w+)": (.*?),?\s*$')
_KIND = {"code": "", "markdown": " (text)", "raw": " (raw)"}


@dataclass(frozen=True)
class Reading:
    file: PullFile  # its text, and the lines it lost, as they read; without the changes that are beside the cells' sources
    cells: tuple[tuple[int, int, str], ...]  # of each: the first line of its source, from 0, how many, and what it is
    beside: tuple[tuple[int, int], ...]  # the lines, from the first to before the last, that changed beside the sources


def reading_of(file: PullFile) -> Reading | None:
    """None for what is no notebook, or does not have each line of its cells on one of its own: it is read as it is."""
    if not is_notebook(file.path) or not file.text:
        return None
    try:
        places = all_cells(file.text)
    except (ValueError, RecursionError):
        return None
    lines = file.text.split("\n")
    begins = [0]
    for line in lines:
        begins.append(begins[-1] + len(line) + 1)
    cells = []
    for number, (kind, strings) in enumerate(places, 1):
        rows = [bisect.bisect_right(begins, start) - 1 for start, _ in strings]
        if rows and rows != list(range(rows[0], rows[0] + len(rows))):
            return None
        for row, (start, end) in zip(rows, strings):
            if (words := _typed(file.text[start - 1 : end + 1])) is None:
                return None
            lines[row] = words
        if rows:
            cells.append((rows[0], len(rows), f"Cell {number}{_KIND.get(kind, '')}"))
    hunks, beside = _by_source(file.hunks, cells)
    return Reading(replace(file, text="\n".join(lines), hunks=tuple(hunks)), tuple(cells), tuple(beside))


def folds_of_cells(reading: Reading, folds: Iterable[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """`folds`, the lines hidden as for any file, with all that is beside the cells: each says the cell that follows."""
    count = (reading.file.text or "").count("\n") + 1
    sources = {line for first, lines, _ in reading.cells for line in range(first, first + lines)}
    shown = sorted(sources - {line for first, lines, _ in folds for line in range(first, first + lines)})
    if not shown:
        return [(0, count, f"{len(reading.cells)} cells{_more(reading, 0, count, sources)}")]
    found, at = [], 0
    for line in [*shown, count]:
        if line > at:
            name = next((name for first, lines, name in reading.cells if first <= line < first + lines), "The end")
            found.append((at, line - at, f"{name}{_more(reading, at, line, sources)}"))
        at = line + 1
    return found


def _more(reading: Reading, first: int, end: int, sources: set[int]) -> str:
    hidden = sum(line in sources for line in range(first, end))
    results = any(begin < end and first < last for begin, last in reading.beside)
    return "".join([
        f", after {hidden} unchanged line{'s' if hidden > 1 else ''}" if hidden else "",
        "; results or details changed" if results else "",
    ])


def _typed(string: str) -> str | None:
    """A line of a source, without its end; None when it holds more than one."""
    words = json.loads(string)
    words = words[:-1] if words.endswith("\n") else words
    return None if "\n" in words or "\r" in words else words


def _by_source(hunks: Iterable[PullHunk], cells: list[tuple[int, int, str]]) -> tuple[list[PullHunk], list[tuple[int, int]]]:
    """The changes of the sources, with the lines they lost as they were typed; where the others are."""
    kept, beside = [], []
    for hunk in hunks:
        first = hunk.new_start - 1 if hunk.new_count else hunk.new_start
        end = first + hunk.new_count
        removed = tuple(_removed(hunk.removed, any(begin <= first <= begin + lines for begin, lines, _ in cells)))
        if removed or any(begin < end and first < begin + lines for begin, lines, _ in cells):
            kept.append(replace(hunk, removed=removed))
        else:
            beside.append((first, max(end, first + 1)))
    return kept, beside


def _removed(lines: Iterable[str], in_source: bool) -> Iterator[str]:
    """Those of a source, as typed, under a line for each cell that is gone. `in_source`: whether the first may be one."""
    gone = ""
    for line in lines:
        if (key := _KEY.match(line)) is not None:
            in_source = key[1] == "source" and key[2] == "["
            if key[1] == "cell_type":
                gone = f"# %%{_KIND.get(key[2].strip(chr(34)), '')}"
        elif in_source and (string := _STRING.match(line)) is not None:
            if gone:
                yield gone
            gone = ""
            yield _typed_or(line, string[1])


def _typed_or(line: str, string: str) -> str:
    try:
        words = _typed(string)
    except ValueError:
        return line
    return line if words is None else words
