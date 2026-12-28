"""What the tools of a JavaScript project print of its files, as facts: webpack, esbuild, Vite, Rollup, Next.js, Babel, ESLint and TypeScript's own
lines when it writes them for people. Those tsc writes for programs are read as a compiler's."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import islice

from candide.core.ansi import strip_ansi
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_output import MOST_OF_A_KIND, SOURCE, resolve, shown

_FILE = r"(?:[A-Za-z]:(?=[\\/]))?[^\s:()][^:()]{0,1000}\.\w{1,10}"
_LONGEST = 4_000  # a line of minified code is no message
_ENTRY = 12  # the lines after a title that may hold its place and its message

_WEBPACK = re.compile(rf"^(?P<severity>ERROR|WARNING)(?:\[\w+\])? in (?P<file>{_FILE})(?P<loader> \([^)]*\))?(?:(?P<sep>[ :])(?P<line>\d+):(?P<column>\d+)(?:-[\d:]+)?)?$")
_WEBPACK_PLACE = re.compile(r"^(?P<line>\d+):(?P<column>\d+)(?:-[\d:]+)?$")  # on a line of its own, as ts-loader has it
_OF_A_LOADER = re.compile(r"^(?:\[tsl\] |Module build failed|Error: Module build failed)")
_BABEL = re.compile(rf"^(?:\w*Error: )?(?P<file>{_FILE}): (?P<message>.+) \((?P<line>\d+):(?P<column>\d+)\)$")
_LOOKED_FROM = re.compile(r"^(?:Module not found: )?(?:Error: )?(?P<message>Can't resolve '[^']*') in '[^']*'$")

_ESBUILD = re.compile(r"^\S+ \[(?P<severity>ERROR|WARNING)\] (?P<message>.+)$")
_ESBUILD_PLACE = re.compile(rf"^ {{4}}(?P<file>{_FILE}):(?P<line>\d+):(?P<column>\d+):$")

_VITE_PLACE = re.compile(rf"^\s*\u256d\u2500+\[ ?(?P<file>{_FILE}):(?P<line>\d+):(?P<column>\d+) ?\]")
_VITE_CODE = re.compile(r"^(?:\[[A-Z_]+\] )?(?:Error: )?")

_ROLLUP = re.compile(rf"^(?:\[!\] )?(?:\([\w -]+\) )?(?:\w*Error: )?(?P<file>{_FILE}) \((?P<line>\d+):(?P<column>\d+)\): (?P<message>.+)$")
_TSC = re.compile(rf"^(?P<file>{_FILE}):(?P<line>\d+):(?P<column>\d+) - (?P<severity>error|warning) (?P<message>.+)$")
_NEXT = re.compile(r"^(?P<file>\./[^\s:][^:]{0,1000}\.\w{1,10}):(?P<line>\d+):(?P<column>\d+)$")

_ESLINT_FILE = re.compile(r"^(?P<file>(?:[A-Za-z]:)?[\\/][^:]{1,1000}\.\w{1,10})$")
_ESLINT = re.compile(r"^ +(?P<line>\d+):(?P<column>\d+) +(?P<severity>error|warning) +(?P<message>\S.*)$")
_ESLINT_RULE = re.compile(r"\s{2,}(?P<rule>[\w@/-]+)$")


@dataclass(frozen=True)
class _Said:
    file: str
    message: str
    line: int = 0  # from 0, as the column
    column: int = 0
    severity: str = "error"


def facts(lines: Iterable[str], folder: pathlib.Path, root: pathlib.Path) -> list[Fact]:
    """`folder`: where the script ran."""
    plain = [strip_ansi(line).rstrip() if len(line) < _LONGEST else "" for line in lines]
    each_once = dict.fromkeys(_said(plain))
    return [_fact(said, folder, root) for said in islice(each_once, MOST_OF_A_KIND)]


def _said(lines: list[str]) -> Iterator[_Said]:
    of_eslint = ""
    for number, line in enumerate(lines):
        if not line:
            of_eslint = ""
        elif match := _ESLINT_FILE.match(line):
            of_eslint = match["file"]
        elif of_eslint and (match := _ESLINT.match(line)):
            yield _at(match, of_eslint, _ESLINT_RULE.sub(r" [\g<rule>]", match["message"]), counted_from=1)
        elif match := _WEBPACK.match(line):
            yield from _of_webpack(match, _after(lines, number))
        elif match := _ESBUILD.match(line):
            yield from _of_esbuild(match, _after(lines, number))
        elif match := _VITE_PLACE.match(line):
            before = next((above.strip() for above in reversed(lines[max(0, number - _ENTRY):number]) if above.strip()), "")
            yield _at(match, match["file"], _VITE_CODE.sub("", before), counted_from=1)
        elif match := _ROLLUP.match(line):
            yield _at(match, match["file"], match["message"], counted_from=0)
        elif match := _TSC.match(line):
            yield _at(match, match["file"], match["message"], counted_from=1)
        elif (match := _NEXT.match(line)) and (message := next(iter(_after(lines, number)), "")):
            yield _at(match, match["file"], message, counted_from=1)


def _after(lines: list[str], number: int) -> list[str]:
    """What is written after a title, up to the next one."""
    after = []
    for line in lines[number + 1:number + 1 + _ENTRY]:
        if _WEBPACK.match(line) or _ESBUILD.match(line):
            break
        if line:
            after.append(line)
    return after


def _of_webpack(title: re.Match, after: list[str]) -> Iterator[_Said]:
    severity = title["severity"].lower()
    placed = title if title["line"] and not title["loader"] else None  # a loader's lines are those of the code it made
    for line in map(str.strip, after):
        if match := _WEBPACK_PLACE.match(line):
            placed = placed or match
        elif match := _BABEL.match(line):
            yield _at(match, match["file"], match["message"], counted_from=0)
            return
        elif not _OF_A_LOADER.match(line):
            looked = _LOOKED_FROM.match(line)
            message = looked["message"] if looked else line
            by_people = title["sep"] == ":"  # fork-ts-checker's, which counts from 1
            yield _at(placed, title["file"], message, counted_from=int(by_people), severity=severity) if placed else _Said(title["file"], message, severity=severity)
            return


def _of_esbuild(title: re.Match, after: list[str]) -> Iterator[_Said]:
    if place := next(filter(None, map(_ESBUILD_PLACE.match, after)), None):
        yield _at(place, place["file"], title["message"], counted_from=0, severity=title["severity"].lower())


def _at(match: re.Match, file: str, message: str, counted_from: int, severity: str = "") -> _Said:
    severity = severity or match.groupdict().get("severity") or "error"
    return _Said(file, message, max(0, int(match["line"][:9]) - 1), max(0, int(match["column"][:9]) - counted_from), severity)


def _fact(said: _Said, folder: pathlib.Path, root: pathlib.Path) -> Fact:
    at = Position(said.line, said.column)
    path = shown(resolve(said.file, folder), root)
    data = {"severity": said.severity, "notes": [], "column": said.column}
    return Fact(kind="diagnostic", location=Location(path, Range(at, at)), source=SOURCE, version=None, message=said.message, data=data)
