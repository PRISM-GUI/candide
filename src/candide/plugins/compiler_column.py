"""A compiler's column as the editor's (UTF-16 units). Clang counts bytes. GCC counts cells of the
screen, a tab going to the next multiple of 8 (-fdiagnostics-column-unit=display, its default)."""

import pathlib
import re
import unicodedata
from collections.abc import Callable, Sequence

_TAB = 8
_SOURCE_LINE = re.compile(r"^\s*\d+ \| ")
_CARET_LINE = re.compile(r"^\s*\| [^^]*\^")


class CompiledSources:
    """The files a build's output names, each read once."""

    def __init__(self, root: pathlib.Path):
        self._root = root
        self._files: dict[str, list[str]] = {}

    def column(self, path: str, row: int, column: int, shown_under: Sequence[str]) -> int:
        """`shown_under` is what the compiler printed after the message: the line, then its caret."""
        lines = self._lines(path)
        if row >= len(lines):
            return column
        return _units_before(lines[row], column, _cells if _caret(shown_under) == column else _bytes)

    def _lines(self, path: str) -> list[str]:
        if path not in self._files:
            try:
                text = (self._root / path).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            self._files[path] = text.split("\n") if text else []
        return self._files[path]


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
