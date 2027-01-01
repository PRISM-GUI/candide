"""What GHDL, Icarus Verilog, slang, Verilator, Yosys and nextpnr say, as facts for Problems, and when a test bench failed. Pure, but for the lines of
the files they name."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_output import SOURCE, resolve, shown

_FILE = r"(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^:\s][^:]*)"
_WORDS = {"error": "error", "failure": "error", "fatal": "error", "syntax error": "error", "sorry": "error", "warning": "warning"}
_SAID = "|".join(_WORDS)
_KEPT = "without a value in every case it keeps the last one, which makes a latch: give one first, or in a default"
# What Verilator warns of that is seldom meant, and what to do. The rest is matters of taste, or slang says it too.
_ADVICE = {
    "BLKSEQ": "the lines after it already read the new value: a register is written with <=",
    "COMBDLY": "<= is for registers, in a block at a clock's edge: write = here",
    "CASEINCOMPLETE": _KEPT,
    "LATCH": _KEPT,
    "MULTIDRIVEN": "",
    "MULTIDRIVENPROC": "a register is written in one block only",
    "UNDRIVEN": "",
}
_LINES = [
    # GHDL: file.vhd:12:16:error: no declaration for "x"
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?P<col>\d+):(?P<said>error|warning): ?(?P<message>.*?)(?: \[-W[\w-]+\])?$"),
    # GHDL, as it runs: file.vhd:24:5:@70ns:(assertion error): expected 6, got 5
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?P<col>\d+):@(?P<time>[^:]*):\((?:assertion|report) (?P<said>\w+)\): ?(?P<message>.*)$"),
    # slang: file.v:12:31: error: expected ';'
    re.compile(rf"^{_FILE}:(?P<line>\d+):(?P<letter>\d+): (?P<said>error|warning): (?P<message>.*?)(?: \[-W[\w-]+\])?$"),
    # Verilator: %Warning-BLKSEQ: file.v:12:7: Blocking assignment '=' in sequential logic process
    re.compile(rf"^%(?P<said>Warning)-(?P<kind>{'|'.join(_ADVICE)}): {_FILE}:(?P<line>\d+):(?P<letter>\d+): (?P<message>.*)$"),
    # Icarus: file.v:12: error: Unknown module type: y
    re.compile(rf"^{_FILE}:(?P<line>\d+): (?P<said>{_SAID})(?::|$) ?(?P<message>.*)$"),
    # Yosys: file.v:3: ERROR: syntax error
    re.compile(rf"^{_FILE}:(?P<line>\d+): (?P<said>ERROR|Warning): ?(?P<message>.*)$"),
    # Yosys: Warning: wire '\foo' is assigned in a block at file.v:2.13-2.21.
    re.compile(rf"^(?P<said>ERROR|Warning): (?P<message>.*) at {_FILE}:(?P<line>\d+)\.(?P<col>\d+)-[\d.]+$"),
    # Yosys: Warning: Replacing memory \\storage with list of registers. See file.v:88
    re.compile(rf"^(?P<said>Warning): (?P<message>.*?)\.? See {_FILE}:(?P<line>\d+)(?:\.\d+-[\d.]+)?$"),
    # Yosys: Warning: Yosys has only limited support for tri-state logic at the moment. (file.v:12)
    re.compile(rf"^(?P<said>Warning): (?P<message>.*?)\.? \({_FILE}:(?P<line>\d+)(?:\.\d+-[\d.]+)?\)$"),
    # Icarus, as it runs: ERROR: file.v:13: expected 6, got 5
    re.compile(rf"^(?P<said>ERROR|FATAL|WARNING)(?P<ran>): {_FILE}:(?P<line>\d+): ?(?P<message>.*)$"),
]
_NO_PLACE = re.compile(r"^(?:[^\s:]*[\\/])?(?:ghdl|iverilog|vvp)?(?:\.exe)?:?(?:error|ERROR): (?P<message>.*)$")
# nextpnr, of the file that gives the pins: a wrong line, a wrong pin, or a port that has none there
_OF_PINS = re.compile(
    r"^(?P<said>ERROR|Warning): (?P<message>.*(?: in line (?P<line>\d+)|\b[Uu]nconstrained\b|\bconstrained to pin\b|\bconstraint\b"
    r"|\bPin \S+ not found\b).*)$"
)
_WRONG_PIN = re.compile(r"constrained to pin '(\w+)'|Pin (\w+) not found")
_GHDL_TIME = re.compile(r"(\d+)(fs|ps|ns|us|ms|sec|s|min|hr)")
_ICARUS_TIME = re.compile(r"^ +Time: (\d+) ")
_FOUND = re.compile(r"\(found: .*\)")
_WHERE = re.compile(r"\(in default configuration of .*\)")  # GHDL's, after a component that is not bound
_OF_INSTANCE = re.compile(r'for default port binding of (component instance ".*"):')  # GHDL's, before each port that is wrong
_NOT_BOUND = re.compile(r'instance ".*" of component ".*" is not bound')
_NO_ENTITY = "the project has no entity of that name. A block of the chip is known when the design is built, and does nothing in a simulation"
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


def read_messages(lines: Iterable[str], root: pathlib.Path, pins: str = "", folder: pathlib.Path | None = None) -> Said:
    """`pins`: the file that gives the board's pins, when it was read. `folder`: where the tools ran, when it is not `root`."""
    lines = list(lines)
    facts, failed_at, placeless, instance = [], None, [], None
    for number, line in enumerate(lines):
        match = next(filter(None, (pattern.match(line) for pattern in _LINES)), None) or (pins and _OF_PINS.match(line))
        if not match:
            if match := _NO_PLACE.match(line):
                placeless.append(match["message"])
            continue
        if (severity := _WORDS.get(match["said"].lower())) is None:
            continue  # a note
        fact = _fact(match, severity, root, pins, folder or root)
        if facts and _FOUND.fullmatch(fact.message) and facts[-1].location.path == fact.location.path:  # GHDL's "';' expected" goes on so
            facts[-1] = replace(facts[-1], message=f"{facts[-1].message} {fact.message}")
            continue
        if _WHERE.fullmatch(fact.message):
            continue
        if said := _OF_INSTANCE.fullmatch(fact.message):
            instance = (fact, said[1])
        elif instance and instance[0].location == fact.location:
            fact = replace(fact, message=f"{fact.message}, for {instance[1]}")
            if facts[-1] is instance[0]:
                facts.pop()
        facts.append(fact)
        if severity == "error" and failed_at is None:
            failed_at = _moment(match, lines[number + 1 : number + 2])
    return Said(tuple(facts), failed_at, tuple(placeless))


def _fact(match: re.Match, severity: str, root: pathlib.Path, pins: str, folder: pathlib.Path) -> Fact:
    path = shown(resolve(match.groupdict().get("file") or pins, folder), root)
    row = max(int(match["line"]) - 1, 0) if match["line"] else _row_of_pin(root / path, match["message"])
    said = match.groupdict()
    letter = said.get("letter")
    column = _editor_column(root / path, row, max(int(letter or said.get("col") or 1) - 1, 0), tab=1 if letter else _TAB)
    at = Position(row, column)
    text = match["message"] or match["said"]
    message = ": ".join(filter(None, [text, _NO_ENTITY if _NOT_BOUND.fullmatch(text) else _ADVICE.get(said.get("kind", ""), "")]))
    ran = said.get("time") is not None or said.get("ran") is not None
    return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, message, data={"severity": severity, "notes": [], "column": column, "ran": ran})


def _row_of_pin(file: pathlib.Path, message: str) -> int:
    """The line that has the pin the message names; the first one when it names none."""
    pin = _WRONG_PIN.search(message)
    if pin is None or not file.is_file():
        return 0
    word = re.compile(rf"\b{pin[1] or pin[2]}\b")
    lines = file.read_text(encoding="utf-8", errors="replace").split("\n")
    return next((row for row, line in enumerate(lines) if word.search(line)), 0)


def _editor_column(file: pathlib.Path, row: int, column: int, tab: int) -> int:
    """All count bytes; GHDL a tab up to the next multiple of 8."""
    if column == 0 or not file.is_file():
        return column
    lines = file.read_text(encoding="utf-8", errors="replace").split("\n")
    at = 0
    for index, letter in enumerate(lines[row] if row < len(lines) else ""):
        if at >= column:
            return index
        at = at // tab * tab + tab if letter == "\t" else at + len(letter.encode())
    return column if row >= len(lines) else len(lines[row])


def _moment(match: re.Match, after: list[str]) -> Moment | None:
    if time := _GHDL_TIME.fullmatch(match.groupdict().get("time") or ""):
        return Moment(int(time[1]), _EXPONENTS[time[2]]) if time[2] in _EXPONENTS else None
    if after and (time := _ICARUS_TIME.match(after[0])):
        return Moment(int(time[1]))
    return None
