"""Where a place in the code of a notebook's cell is in its file, for what a language server says of one: it counts the
lines in the cell. Pure, but for `NotebookPlaces`, which reads the files."""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Iterator
from json.decoder import scanstring
from typing import NamedTuple

from candide.core.files import read_regular
from candide.core.location import Position, Range
from candide.core.notebook import MOST_BYTES

_SPACE = re.compile(r"[ \t\r\n]*")
_PIECE = re.compile(r"\\u[0-9a-fA-F]{4}|\\.|[^\\]", re.DOTALL)  # of a string in JSON, each a character, or half of one
_MOST_KEPT = 8


class Cell(NamedTuple):
    """Where its parts are in the text of the file, each from its first character to after the last one."""

    kind: str
    strings: list[tuple[int, int]]  # of its source, between their quotes
    members: list[tuple[str, int, int]]  # the name and the value of each


def code_cells(text: str) -> list[list[tuple[int, int]]]:
    """Of each cell with code, where the strings of its source are."""
    return [cell.strings for cell in all_cells(text) if cell.kind == "code"]


def all_cells(text: str) -> list[Cell]:
    """Those with a source. ValueError for what is no notebook."""
    cells = dict(_members(text, _start(text, 0))).get("cells")  # of two, the last one counts, as for whoever reads JSON
    found = []
    for at in _elements(text, cells) if cells is not None else ():
        members = [(key, value, _value(text, value)[1]) for key, value in _members(text, at)]
        parts = {key: value for key, value, _ in members}
        if "source" in parts and "cell_type" in parts:
            source = parts["source"]
            strings = [source] if text[source] == '"' else list(_elements(text, source))
            if any(text[at] != '"' for at in strings):
                raise ValueError("a source that is no text")
            within = [(each + 1, scanstring(text, each + 1)[1] - 1) for each in strings]
            found.append(Cell(str(_value(text, parts["cell_type"])[0]), within, members))
    return found


def cell_spans(text: str) -> tuple[tuple[int, int], list[tuple[int, int]]]:
    """The inside of the list of the cells, and each cell in it. ValueError for what is no notebook."""
    at = dict(_members(text, _start(text, 0))).get("cells")
    if at is None:
        raise ValueError("no cells")
    return (at + 1, _value(text, at)[1] - 1), [(each, _value(text, each)[1]) for each in _elements(text, at)]


def range_in_file(text: str, strings: list[tuple[int, int]], at: Range) -> Range | None:
    """None when the cell has no such place."""
    wanted = [(at.start.line, at.start.character), (at.end.line, at.end.character)]
    offsets = {}
    for place, offset in _characters(text, strings):
        if place in wanted:
            offsets.setdefault(place, offset)
            if len(offsets) == len(set(wanted)):
                return Range(*(_position(text, offsets[each]) for each in wanted))
    return None


def _characters(text: str, strings: list[tuple[int, int]]) -> Iterator[tuple[tuple[int, int], int]]:
    """(line, UTF-16 character) in the cell, and where that is in the file; then the end."""
    line = column = 0
    offset = 0
    for start, end in strings:
        for piece in _PIECE.finditer(text, start, end):
            yield (line, column), piece.start()
            written = piece[0]
            if written in ("\\n", "\n"):
                line, column = line + 1, 0
            else:
                column += 2 if len(written) == 1 and ord(written) > 0xFFFF else 1
        offset = end
    if strings:
        yield (line, column), offset


def _position(text: str, offset: int) -> Position:
    begin = text.rfind("\n", 0, offset) + 1
    return Position(text.count("\n", 0, offset), len(text[begin:offset].encode("utf-16-le", "surrogatepass")) // 2)


def _start(text: str, at: int) -> int:
    return _SPACE.match(text, at).end()


def _value(text: str, at: int) -> tuple[object, int]:
    return json.JSONDecoder().raw_decode(text, at)


def _members(text: str, at: int) -> Iterator[tuple[str, int]]:
    """Of the object that begins at `at`: each key, and where its value begins."""
    if text[at : at + 1] != "{":
        raise ValueError("not an object")
    at = _start(text, at + 1)
    while text[at : at + 1] == '"':
        key, at = scanstring(text, at + 1)
        at = _start(text, _start(text, at) + 1)  # after the colon
        yield key, at
        at = _start(text, _value(text, at)[1])
        at = _start(text, at + 1) if text[at : at + 1] == "," else at


def _elements(text: str, at: int) -> Iterator[int]:
    """Where each value of the array that begins at `at` begins."""
    if text[at : at + 1] != "[":
        raise ValueError("not an array")
    at = _start(text, at + 1)
    while text[at : at + 1] not in ("]", ""):
        yield at
        at = _start(text, _value(text, at)[1])
        at = _start(text, at + 1) if text[at : at + 1] == "," else at


class NotebookPlaces:
    """The notebooks a server spoke of last, as they are on the disk, where it reads them."""

    def __init__(self) -> None:
        self._read: dict[pathlib.Path, tuple[tuple[int, int], str, list[list[tuple[int, int]]]]] = {}

    def in_file(self, file: pathlib.Path, cell: int, at: Range) -> Range | None:
        """`cell`: its number among those with code, from 0. None when the file has no such place (any more)."""
        try:
            text, cells = self._cells(file)
        except (OSError, ValueError, RecursionError):
            return None
        return range_in_file(text, cells[cell], at) if 0 <= cell < len(cells) else None

    def _cells(self, file: pathlib.Path) -> tuple[str, list[list[tuple[int, int]]]]:
        about = file.stat()
        now = about.st_mtime_ns, about.st_size
        known = self._read.get(file)
        if known is None or known[0] != now:
            text = read_regular(file, MOST_BYTES, allow_symlink=False).decode()
            self._read = {**dict(list(self._read.items())[1 - _MOST_KEPT :]), file: (now, text, code_cells(text))}
            known = self._read[file]
        return known[1], known[2]


def in_json(words: str) -> str:
    """As it is written inside a string of the file."""
    return json.dumps(words, ensure_ascii=False)[1:-1]
