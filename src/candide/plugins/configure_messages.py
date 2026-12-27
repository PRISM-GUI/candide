"""What Meson, CMake and Zephyr say when a build folder cannot be set up: errors at the line of the project's own build files."""

from __future__ import annotations

import itertools
import pathlib
import re
from collections.abc import Iterable, Iterator, Sequence

from candide.core.ansi import strip_ansi
from candide.core.facts import Fact, Location, Position, Range
from candide.core.files import project_text
from candide.core.workspace import is_network_path, is_vendored
from candide.plugins import zephyr_messages
from candide.plugins.compiler_output import resolve, shown

SOURCE = "configure"
_MESON = re.compile(r"(?P<file>(?:[A-Za-z]:)?[^:]*meson(?:\.build|\.options|_options\.txt)):(?P<line>\d+):(?P<column>\d+): ERROR: (?P<said>.+)")
_CMAKE = re.compile(r"CMake Error at (?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+)(?: \((?P<command>[^)]*)\))?:$")
_CALLED = re.compile(r"  (?P<file>(?:[A-Za-z]:)?[^:]+):(?P<line>\d+) \((?P<command>[^)]*)\)$")
_GOES_ON = re.compile(r"[a-z]|/|[A-Z]:[/\\]")  # a sentence, or the path that CMake sets apart in the middle of one
_PLACELESS = "CMake Error: "
_CALLS = "Call Stack (most recent call first):"
# What a function of the project does for the one who calls it: the mistake is in what it was given. And the commands that read a file, not a function.
_FOR_ITS_CALLER = re.compile(r"message|find_package|target_\w+", re.IGNORECASE)
_READS_A_FILE = re.compile(r"include|find_package|add_subdirectory", re.IGNORECASE)
_HINTS = "Possible reasons include:"


def says_where(lines: Iterable[str]) -> bool:
    return any(_MESON.match(line) or _CMAKE.match(line) or zephyr_messages.is_said(line) for line in map(strip_ansi, lines))


def configure_errors(lines: Sequence[str], root: pathlib.Path, folder: pathlib.Path, source: pathlib.Path) -> list[Fact]:
    """`folder`: the build folder, in which ninja asks Meson again. `source`: what it is made from, from where CMake names every file."""
    plain = [strip_ansi(line) for line in lines]
    found = [*_of_meson(plain, root, folder), *(_of_zephyr(plain, root, source) or _of_cmake(plain, root, source))]
    return list({(fact.location.path, fact.location.range.start.line, fact.message): fact for fact in found}.values())


def _of_meson(lines: list[str], root: pathlib.Path, folder: pathlib.Path) -> Iterator[Fact]:
    for match in filter(None, map(_MESON.match, lines)):
        ran_in = folder if match["file"].startswith("..") else root
        if (path := _own(match["file"], ran_in, root)) is not None:
            yield _error(path, int(match["line"]), int(match["column"]), match["said"])


def first_reason(lines: Iterable[str]) -> str:
    """Why it stopped, in the words of Meson or CMake; "" when they do not say."""
    plain = [strip_ansi(line) for line in lines]
    for at, line in enumerate(plain):
        if match := _MESON.match(line):
            return match["said"].removeprefix("Problem encountered: ")
        if _CMAKE.match(line):
            return _paragraphs(plain[at + 1:])[0]
        if line.startswith(_PLACELESS):
            return line.removeprefix(_PLACELESS)
    return ""


def configure_warnings(lines: Sequence[str], root: pathlib.Path, source: pathlib.Path) -> list[Fact]:
    """What the project asked for and does not get, in a build folder that is set up all the same."""
    return _of_zephyr([strip_ansi(line) for line in lines], root, source, zephyr_messages.options_not_taken, "warning")


def _of_zephyr(lines: list[str], root: pathlib.Path, source: pathlib.Path, said_by=zephyr_messages.mistakes, severity: str = "error") -> list[Fact]:
    text_of = lambda file: (project_text(root, {}, path) or "") if (path := _own(file, source, root)) is not None else ""
    found = ((_own(each.file, source, root), each) for each in said_by(lines, text_of))
    return [_fact(path, each.line, max(each.column - 1, 0), each.said, severity) for path, each in found if path is not None]


def _of_cmake(lines: list[str], root: pathlib.Path, source: pathlib.Path) -> Iterator[Fact]:
    for at, line in enumerate(lines):
        if not (match := _CMAKE.match(line)):
            continue
        said, calls = _paragraphs(lines[at + 1:])
        places = [match, *filter(None, map(_CALLED.match, calls))]
        own = [(path, int(each["line"]), each["command"] or "") for each in places if (path := _own(each["file"], source, root)) is not None]
        if own:
            path, number, _command = _asked_at(own)
            yield _error(path, number, 0, said)


def _asked_at(places: list[tuple[str, int, str]]) -> tuple[str, int, str]:
    """Where the project asked for what failed, `places` being the last call first: not in the function that all its parts go through."""
    if not _FOR_ITS_CALLER.fullmatch(places[0][2]):
        return places[0]
    return next((place for place, caller in itertools.pairwise(places) if _READS_A_FILE.fullmatch(caller[2])), places[-1])


def _paragraphs(lines: list[str]) -> tuple[str, list[str]]:
    """What an error of CMake says first, and the lines of who called whom."""
    end = next((at for at, line in enumerate(lines) if line and not line.startswith("  ") and line != _CALLS), len(lines))
    body = lines[:end]
    calls = body.index(_CALLS) if _CALLS in body else len(body)
    texts = [" ".join(map(str.strip, group)) for filled, group in itertools.groupby(body[:calls], lambda line: bool(line.strip())) if filled]
    said = texts[0] if texts else ""
    for before, text in itertools.pairwise(texts):
        if not before.endswith(":") and not _GOES_ON.match(text):
            break
        said += f" {text}"
        if text.endswith(_HINTS):
            break
    return said.removesuffix(_HINTS).rstrip(), body[calls + 1:]


def _own(file: str, base: pathlib.Path, root: pathlib.Path) -> str | None:
    """Its path in the project; None for a module of CMake, a library or what is not there."""
    if is_network_path(file):
        return None
    path = shown(resolve(file, base), root)
    return path if not pathlib.PurePath(path).is_absolute() and not is_vendored(path) and (root / path).is_file() else None


def _error(path: str, line: int, column: int, said: str) -> Fact:
    return _fact(path, line, column, said, "error")


def _fact(path: str, line: int, column: int, said: str, severity: str) -> Fact:
    at = Position(max(line - 1, 0), column)
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, said or "the build cannot be set up", data={"severity": severity})
