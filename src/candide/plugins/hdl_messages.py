"""What GHDL and Icarus Verilog say, as facts for Problems, and when a test bench failed. Pure, but for the lines of
the files they name."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_output import SOURCE, resolve, shown

_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\s][^:]*)"
_WORDS = {"error": "error", "failure": "error", "fatal": "error", "syntax error": "error", "sorry": "error", "warning": "warning"}
_SAID = "|".join(_WORDS)
_LINES = [
    # GHDL: file.vhd:12:16:error: no declaration for "x"
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?P<col>\d+):(?P<said>error|warning): ?(?P<message>.*)$"),
    # GHDL, as it runs: file.vhd:24:5:@70ns:(assertion error): expected 6, got 5
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?P<col>\d+):@(?P<time>[^:]*):\((?:assertion|report) (?P<said>\w+)\): ?(?P<message>.*)$"),
    # Icarus: file.v:12: error: Unknown module type: y
    re.compile(rf"^{_FILE}:(?P<line>\d+): (?P<said>{_SAID})(?::|$) ?(?P<message>.*)$"),
    # Icarus, as it runs: ERROR: file.v:13: expected 6, got 5
    re.compile(rf"^(?P<said>ERROR|FATAL|WARNING): {_FILE}:(?P<line>\d+): ?(?P<message>.*)$"),
]
_NO_PLACE = re.compile(r"^(?:[^\s:]*[\\/])?(?:ghdl|iverilog|vvp)?(?:\.exe)?:?(?:error|warning): (?P<message>.*)$")
_GHDL_TIME = re.compile(r"(\d+)(fs|ps|ns|us|ms|sec|s|min|hr)")
_ICARUS_TIME = re.compile(r"^ +Time: (\d+) ")
_TAB = 8
_EXPONENTS = {"fs": -15, "ps": -12, "ns": -9, "us": -6, "ms": -3, "sec": 0, "s": 0}


@dataclass(frozen=True)
class Moment:
    """A time of the simulation; without an exponent, in the unit of its waves."""

    count: int
    exponent: int | None = None

    def in_units_of(self, exponent: int) -> int:
        apart = 0 if self.exponent is None else self.exponent - exponent
        return self.count * 10**apart if apart >= 0 else self.count // 10**-apart


@dataclass(frozen=True)
class Said:
    facts: tuple[Fact, ...]
    failed_at: Moment | None  # of the first error as it ran
    placeless: tuple[str, ...]  # errors that name no file

    def count(self, severity: str) -> int:
        return sum(fact.data["severity"] == severity for fact in self.facts)


def read_messages(lines: Iterable[str], root: pathlib.Path) -> Said:
    lines = list(lines)
    facts, failed_at, placeless = [], None, []
    for number, line in enumerate(lines):
        if (match := next(filter(None, (pattern.match(line) for pattern in _LINES)), None)) is None:
            if match := _NO_PLACE.match(line):
                placeless.append(match["message"])
            continue
        if (severity := _WORDS.get(match["said"].lower())) is None:
            continue  # a note
        facts.append(_fact(match, severity, root))
        if severity == "error" and failed_at is None:
            failed_at = _moment(match, lines[number + 1 : number + 2])
    return Said(tuple(facts), failed_at, tuple(placeless))


def _fact(match: re.Match, severity: str, root: pathlib.Path) -> Fact:
    path = shown(resolve(match["file"], root), root)
    column = _editor_column(root / path, int(match["line"]) - 1, max(int(match.groupdict().get("col") or 1) - 1, 0))
    at = Position(int(match["line"]) - 1, column)
    message = match["message"] or match["said"]
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, message, data={"severity": severity, "notes": [], "column": column})


def _editor_column(file: pathlib.Path, row: int, column: int) -> int:
    """GHDL counts bytes, and a tab up to the next multiple of 8."""
    if column == 0 or not file.is_file():
        return column
    lines = file.read_text(encoding="utf-8", errors="replace").split("\n")
    at = 0
    for index, letter in enumerate(lines[row] if row < len(lines) else ""):
        if at >= column:
            return index
        at = at // _TAB * _TAB + _TAB if letter == "\t" else at + len(letter.encode())
    return column if row >= len(lines) else len(lines[row])


def _moment(match: re.Match, after: list[str]) -> Moment | None:
    if time := _GHDL_TIME.fullmatch(match.groupdict().get("time") or ""):
        return Moment(int(time[1]), _EXPONENTS[time[2]]) if time[2] in _EXPONENTS else None
    if after and (time := _ICARUS_TIME.match(after[0])):
        return Moment(int(time[1]))
    return None
