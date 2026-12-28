"""What go prints: the errors of a build (`geo/geo.go:3:38: undefined: x`), those of `go vet`, and with `go test -json` an
event a line for each thing a test did."""

from __future__ import annotations

import functools
import json
import pathlib
import re
from dataclasses import dataclass, field

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_column import CompiledSources
from candide.plugins.compiler_output import SOURCE, resolve, shown
from candide.plugins.failing_place import own_place
from candide.plugins.go_races import races_of

_PROBLEM = re.compile(r"^(?:vet: )?(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^\s:][^:]*\.(?:go|mod|work|s|c|h)):(?P<line>\d+)(?::(?P<column>\d+))?: (?P<message>.+)$")
_OF_THE_C_COMPILER = re.compile(r"(?P<severity>warning|(?:fatal )?error): (?P<message>.+)")  # which go runs for cgo
_COMPILED = re.compile(r"^[\w.~/-]+$")  # `-v` names each package it compiles
_NO_COMPILER = re.compile(r"go: -race requires cgo|cgo: C compiler .* not found")
_NO_DETECTOR = "-race is not supported on "  # and the machine's kind
_BROKEN_COLOUR = re.compile(r"(?<!\x1b)\[(?=\d{1,3}(?:;\d{1,3}){0,8}m)", re.ASCII)  # `go test -json` takes the escape letter for its own mark
_FRAMES = ("=== ", "--- ", "PASS", "FAIL", "ok  ")


@dataclass
class TestRun:
    """One test of a package, as its events tell."""

    __test__ = False

    result: str = ""  # "pass", "fail", "skip"; "" when it did not end
    seconds: float = 0.0
    lines: list[str] = field(default_factory=list)
    error: str = ""  # the first line go marks as an error


class GoMessages:
    """One run of go, fed line by line. `folder`: where it runs, else the project's."""

    def __init__(self, root: pathlib.Path, severity: str = "error", folder: pathlib.Path | None = None):
        self._root, self._severity, self._folder = root, severity, folder or root
        self.compiled = False
        self.no_races = ""  # why go could not look for races
        self._outside: list[str] = []  # what a package's tests printed while none ran
        self.tests: dict[tuple[str, str], TestRun] = {}  # (package, test)
        self._built: list[str] = []  # what the compiler said

    def read(self, line: str) -> list[str]:
        try:
            event = json.loads(line) if line.startswith("{") else None
            return self._event(event) if isinstance(event, dict) and "Action" in event else self._line(line)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):  # a program that prints alike
            return [line]

    def _line(self, line: str) -> list[str]:
        self.compiled = self.compiled or bool(_COMPILED.match(line))
        if _NO_COMPILER.match(line):
            self.no_races = "go finds races only with a C compiler, and there is none: File > Set Up Tools says how to get one"
        elif line.startswith(_NO_DETECTOR):
            self.no_races = f"go has no race detector for {line.removeprefix(_NO_DETECTOR)}"
        self._built.append(line)
        return [line]

    def _event(self, event: dict) -> list[str]:
        action, said = event["Action"], _BROKEN_COLOUR.sub("\x1b[", event.get("Output", "").rstrip("\n"))
        if action == "build-output":
            return self._line(said)
        if test := event.get("Test"):
            run = self.tests.setdefault((event["Package"], test), TestRun())
            if action in ("pass", "fail", "skip"):
                run.result, run.seconds = action, event.get("Elapsed", 0.0)
            elif action == "output" and not said.lstrip().startswith(_FRAMES):
                run.lines.append(said)
                run.error = run.error or (said if event.get("OutputType") == "error" else "")
        elif action == "output":
            self._outside.append(said)
        return [said] if action == "output" and said and not said.startswith("=== ") else []

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        found: list[Fact] = []
        sources = CompiledSources(self._root)
        for line in self._built:
            if match := _PROBLEM.match(line):
                if not match["message"].startswith("note: "):
                    found.append(self._problem(match, sources))
            elif found and line.startswith("\t"):
                found[-1].data["notes"].append(line.strip())
        races = races_of(self._outside, functools.partial(own_place, folder=self._folder, root=self._root))
        return found + [error_at(place, said, notes) for place, said, notes in races]

    def _problem(self, match: re.Match, sources: CompiledSources) -> Fact:
        path = shown(resolve(match["file"], self._folder), self._root)
        row, column = max(int(match["line"]) - 1, 0), max(int(match["column"] or 1) - 1, 0)
        at = Position(row, sources.column(path, row, column, ()))
        of_c = _OF_THE_C_COMPILER.match(match["message"])
        severity, message = (of_c["severity"].split()[-1], of_c["message"]) if of_c else (self._severity, match["message"])
        return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, message, data={"severity": severity, "notes": [], "column": column})


def error_at(place: tuple[str, int], said: str, notes: list[str]) -> Fact:
    """What was found as the program ran: a line (from 0) of the project."""
    at = Position(place[1], 0)
    return Fact("diagnostic", Location(place[0], Range(at, at)), SOURCE, None, said, data={"severity": "error", "notes": notes})
