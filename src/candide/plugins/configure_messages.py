"""What Meson and CMake say when a build folder cannot be set up: errors at the line of the project's own build files."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable, Iterator, Sequence

from candide.core.ansi import strip_ansi
from candide.core.facts import Fact, Location, Position, Range
from candide.core.workspace import is_network_path, is_vendored
from candide.plugins.compiler_output import resolve, shown

SOURCE = "configure"
_MESON = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^:]*meson(?:\.build|\.options|_options\.txt)):(?P<line>\d+):(?P<column>\d+): ERROR: (?P<said>.+)")
_CMAKE = re.compile(r"CMake Error at (?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+)(?: \([^)]*\))?:$")
_CALLED = re.compile(r"  (?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+) \([^)]*\)$")
_CALLS = "Call Stack (most recent call first):"


def says_where(lines: Iterable[str]) -> bool:
    return any(_MESON.match(line) or _CMAKE.match(line) for line in map(strip_ansi, lines))


def configure_errors(lines: Sequence[str], root: pathlib.Path, folder: pathlib.Path, source: pathlib.Path) -> list[Fact]:
    """`folder`: the build folder, in which ninja asks Meson again. `source`: what it is made from, from where CMake names every file."""
    plain = [strip_ansi(line) for line in lines]
    found = [*_of_meson(plain, root, folder), *_of_cmake(plain, root, source)]
    return list({(fact.location.path, fact.location.range.start.line, fact.message): fact for fact in found}.values())


def _of_meson(lines: list[str], root: pathlib.Path, folder: pathlib.Path) -> Iterator[Fact]:
    for match in filter(None, map(_MESON.match, lines)):
        ran_in = folder if match["file"].startswith("..") else root
        if (path := _own(match["file"], ran_in, root)) is not None:
            yield _error(path, int(match["line"]), int(match["column"]), match["said"])


def _of_cmake(lines: list[str], root: pathlib.Path, source: pathlib.Path) -> Iterator[Fact]:
    for at, line in enumerate(lines):
        if not (match := _CMAKE.match(line)):
            continue
        said, calls = _paragraphs(lines[at + 1:])
        places = [match, *filter(None, map(_CALLED.match, calls))]
        own = ((path, int(each["line"])) for each in places if (path := _own(each["file"], source, root)) is not None)
        if (place := next(own, None)) is not None:
            yield _error(*place, 0, said)


def _paragraphs(lines: list[str]) -> tuple[str, list[str]]:
    """The first one of an error of CMake, and the lines of who called whom."""
    end = next((at for at, line in enumerate(lines) if line and not line.startswith("  ") and line != _CALLS), len(lines))
    body = lines[:end]
    calls = body.index(_CALLS) if _CALLS in body else len(body)
    texts = body[:calls]
    first = next((at for at, line in enumerate(texts) if line.strip()), 0)
    last = next((at for at, line in enumerate(texts) if at > first and not line.strip()), len(texts))
    return " ".join(line.strip() for line in texts[first:last]), body[calls + 1:]


def _own(file: str, base: pathlib.Path, root: pathlib.Path) -> str | None:
    """Its path in the project; None for a module of CMake, a library or what is not there."""
    if is_network_path(file):
        return None
    path = shown(resolve(file, base), root)
    return path if not pathlib.PurePath(path).is_absolute() and not is_vendored(path) and (root / path).is_file() else None


def _error(path: str, line: int, column: int, said: str) -> Fact:
    at = Position(max(line - 1, 0), column)
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, said or "the build cannot be set up", data={"severity": "error"})
