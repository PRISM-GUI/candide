"""A place in a file as people and programs write it: `app.py:42`, `src/a.cpp:42:7: error: ...`,
`File "a.py", line 42`, `a.cpp(42,7)`."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from typing import NamedTuple

_DRIVE = r"(?:[A-Za-z]:(?=[\\/]))?"
_BEFORE = r"^\s*(?:(?:-->|at|from|In file included from)\s+)?"
_WRITTEN = (
    re.compile(r'File "(?P<file>[^"\n]+)", line (?P<line>\d+)(?P<col>)'),
    re.compile(rf"{_BEFORE}(?P<file>{_DRIVE}[^:\n]*\.\w+)\((?P<line>\d+)(?:[,:]\s?(?P<col>\d+))?\)"),
    re.compile(rf"{_BEFORE}(?P<file>{_DRIVE}[^:\n]*):(?:(?P<line>\d+)(?::(?P<col>\d+))?)?"),
)


class Place(NamedTuple):
    path: str  # "": the file shown
    line: int | None  # from 0; None while it is not written yet
    column: int  # from 0


def place_of(text: str) -> Place | None:
    """The first place `text` names, None when it names none."""
    match = next((match for pattern in _WRITTEN if (match := pattern.search(text))), None)
    if match is None:
        return None
    line = max(int(match["line"]) - 1, 0) if match["line"] else None
    return Place(match["file"].strip().replace("\\", "/"), line, max(int(match["col"] or 1) - 1, 0))


def in_project(root: pathlib.Path, path: str) -> str:
    """`path` from the project's folder when it is in it; a build prints `../src/a.cpp`, from its own."""
    if pathlib.PurePath(path).is_absolute():
        return pathlib.PurePath(path).relative_to(root).as_posix() if pathlib.PurePath(path).is_relative_to(root) else path
    return re.sub(r"^(?:\.{1,2}/)+", "", path)


def files_ending(files: Iterable[str], path: str) -> list[str]:
    """The files with the name `path` ends in, those that share more of its folders first: another machine
    has the project in another place."""
    wanted = path.split("/")
    named = [file for file in files if file.rpartition("/")[2] == wanted[-1]]
    return sorted(named, key=lambda file: (-_shared(file.split("/"), wanted), len(file), file))


def _shared(parts: list[str], wanted: list[str]) -> int:
    pairs = zip(reversed(parts), reversed(wanted))
    return next((count for count, (one, other) in enumerate(pairs) if one != other), min(len(parts), len(wanted)))
