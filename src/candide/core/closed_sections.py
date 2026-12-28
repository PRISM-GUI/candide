"""The parts of the project's files the user closed (code folding), for when a file is opened again: kept in the
project's `.candide` folder. A file may have changed meanwhile: a line is known by its text."""

from __future__ import annotations

import json
import pathlib
import threading
from collections.abc import Iterable, Sequence

from candide.core.files import read_json, write_atomic
from candide.core.workspace import names_a_project_file

_KEPT_FILES = 300
_KEPT_LINES = 500  # of one file
_LONGEST = 200  # characters of a line
_MAX_BYTES = 4_000_000

Line = tuple[int, str]  # its number, from 0, and its text


def found_again(kept: Iterable[Line], lines: Sequence[str]) -> list[int]:
    """Where the lines are now: at their place, or at the only one with their text."""
    kept = list(kept)
    if all(0 <= number < len(lines) and lines[number][:_LONGEST] == text for number, text in kept):  # nothing moved
        return sorted({number for number, _text in kept})
    places: dict[str, list[int]] = {}
    for number, line in enumerate(lines):
        places.setdefault(line[:_LONGEST], []).append(number)
    found = set()
    for number, text in kept:
        at = places.get(text, [])
        if number in at or len(at) == 1:
            found.add(number if number in at else at[0])
    return sorted(found)


class ClosedSections:
    def __init__(self, folder: pathlib.Path | None):
        """`folder`: None keeps nothing on disk."""
        self._file = folder / "closed_sections.kept" if folder is not None else None
        stored = read_json(self._file, _MAX_BYTES, allow_symlink=False) if self._file else None
        self._files: dict[str, list[Line]] = _checked(stored)
        self._lock = threading.RLock()

    def heads(self, path: str, text: str) -> list[int]:
        with self._lock:
            return found_again(self._files[path], text.split("\n")) if path in self._files else []

    def note(self, path: str, text: str, heads: Iterable[int]) -> None:
        """The file last noted is the last one forgotten."""
        lines = text.split("\n")
        with self._lock:
            self._files.pop(path, None)
            if kept := [(head, lines[head][:_LONGEST]) for head in heads if head < len(lines)][:_KEPT_LINES]:
                self._files[path] = kept

    def move(self, old: str, new: str) -> None:
        with self._lock:
            if old in self._files:
                self._files[new] = self._files.pop(old)

    def paths(self) -> list[str]:
        with self._lock:
            return list(self._files)

    def text(self) -> str:
        """For `write`, on any thread."""
        with self._lock:
            return json.dumps(dict(list(self._files.items())[-_KEPT_FILES:]))

    def write(self, text: str) -> None:
        if self._file is not None:
            write_atomic(self._file, text)


def _checked(stored: object) -> dict[str, list[Line]]:
    """A cloned project could ship its own."""
    files = stored.items() if isinstance(stored, dict) else ()
    return {path: _lines(kept) for path, kept in files if names_a_project_file(path) and isinstance(kept, list)}


def _lines(kept: list) -> list[Line]:
    return [(each[0], each[1]) for each in kept[:_KEPT_LINES] if _is_line(each)]


def _is_line(each: object) -> bool:
    return isinstance(each, list) and len(each) == 2 and type(each[0]) is int and each[0] >= 0 and isinstance(each[1], str)
