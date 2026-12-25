"""A compiler's column as the editor's (UTF-16 units). Clang counts bytes. GCC counts cells of the
screen, a tab going to the next multiple of 8 (-fdiagnostics-column-unit=display, its default)."""

import pathlib
import re
import unicodedata
from collections.abc import Callable, Sequence

from candide.core.imports import CPP_SUFFIXES
from candide.core.workspace import is_network_path

_TAB = 8
_SOURCE_LINE = re.compile(r"^\s*\d+ \| ")
_UNDER = re.compile(r"^\s*\|(?:\s|$)")
_MOST_ROWS = 24  # of a message, its source line and its caret, on a narrow terminal
_CARET_LINE = re.compile(r"^\s*\| [^^]*\^")


class CompiledSources:
    """The files a build's output names, each read once."""

    def __init__(self, root: pathlib.Path):
        self._root = root
        self._files: dict[str, list[str]] = {}

    def column(self, path: str, row: int, column: int, shown_under: Sequence[str]) -> int:
        """`shown_under` is what the compiler printed after the message: the line, then its caret."""
        lines = self._lines(path)
        return editor_column(lines[row], column, shown_under) if row < len(lines) else column

    def _lines(self, path: str) -> list[str]:
        if is_network_path(path):
            return []
        if path not in self._files:
            try:
                text = (self._root / path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            self._files[path] = text.split("\n") if text else []
        return self._files[path]


def editor_column(line: str, column: int, shown_under: Sequence[str]) -> int:
    return _units_before(line, column, _cells if _caret(shown_under) == column else _bytes)


def is_compiled(path: str) -> bool:
    """Other tools (ruff, mypy) count letters."""
    return pathlib.PurePath(path).suffix.lower() in CPP_SUFFIXES


def column_said(said: str, path: str, row: int, column: int, code: str) -> int:
    """The editor's column in the line `code` of `path`, of a place (from 0) that GCC or clang gives in the text
    `said`. The same column when they do not: MSVC counts letters."""
    if not is_compiled(path):
        return column
    lines = said.split("\n")
    place = re.compile(rf"{re.escape(pathlib.PurePath(path).name)}:{row + 1}:{column + 1}: ")
    at = next((number for number, line in enumerate(lines) if place.search(line)), None)
    if at is None:
        return column
    shown_under = lines[at + 1 : at + 3]
    if _caret(shown_under) is None:
        shown_under = _rejoined(lines[at + 1 : at + 1 + _MOST_ROWS], max(_width(line) for line in lines[at : at + 1 + _MOST_ROWS]))
    return editor_column(code, column, shown_under)


def _rejoined(rows: Sequence[str], width: int) -> list[str]:
    """The source line and its caret line, of rows that a terminal `width` cells wide may have cut them into."""
    source = next((at for at, row in enumerate(rows) if _SOURCE_LINE.match(row)), None)
    if source is None:
        return []
    bar = rows[source].index("|")
    under = next((at for at in range(source + 1, len(rows)) if _UNDER.match(rows[at]) and rows[at].index("|") == bar), None)
    if under is None:
        return []
    caret = ""
    for row in rows[under:]:
        if "^" in row:
            return [rows[source], caret + row]
        caret += row.ljust(width)  # a terminal leaves out the blanks at the end of a row
    return []


def _width(row: str) -> int:
    return sum(_cells(letter, at) for at, letter in enumerate(row))


def _caret(shown_under: Sequence[str]) -> int | None:
    """The cell the caret points to, from 0. Both compilers print the source with its tabs expanded."""
    if len(shown_under) < 2 or not _SOURCE_LINE.match(shown_under[0]):
        return None
    caret = _CARET_LINE.match(shown_under[1])
    return caret.end() - 1 - (shown_under[1].index("|") + 2) if caret else None


def _bytes(letter: str, _at: int) -> int:
    return len(letter.encode("utf-8", errors="replace"))


def _cells(letter: str, at: int) -> int:
    if letter == "\t":
        return _TAB - at % _TAB
    if unicodedata.combining(letter):
        return 0
    return 2 if unicodedata.east_asian_width(letter) in "WF" else 1


def _units_before(line: str, column: int, size: Callable[[str, int], int]) -> int:
    at = units = 0
    for letter in line:
        if at >= column:
            break
        at += size(letter, at)
        units += 2 if ord(letter) > 0xFFFF else 1
    return units
