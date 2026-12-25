"""What go prints: the errors of a build (`geo/geo.go:3:38: undefined: x`), those of `go vet`, and with `go test -json` an
event a line for each thing a test did."""

from __future__ import annotations

import json
import pathlib
import re
from dataclasses import dataclass, field

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_column import CompiledSources
from candide.plugins.compiler_output import SOURCE, resolve, shown

_PROBLEM = re.compile(r"^(?:vet: )?(?P<file>(?:[A-Za-z]:(?=[\\/]))?[^\s:][^:]*\.(?:go|mod|work|s|c|h)):(?P<line>\d+)(?::(?P<column>\d+))?: (?P<message>.+)$")
_COMPILED = re.compile(r"^[\w.~/-]+$")  # `-v` names each package it compiles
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
        self._built.append(line)
        return [line]

    def _event(self, event: dict) -> list[str]:
        action, said = event["Action"], event.get("Output", "").rstrip("\n")
        if action == "build-output":
            return self._line(said)
        if test := event.get("Test"):
            run = self.tests.setdefault((event["Package"], test), TestRun())
            if action in ("pass", "fail", "skip"):
                run.result, run.seconds = action, event.get("Elapsed", 0.0)
            elif action == "output" and not said.lstrip().startswith(_FRAMES):
                run.lines.append(said)
                run.error = run.error or (said if event.get("OutputType") == "error" else "")
        return [said] if action == "output" and said and not said.startswith("=== ") else []

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        found: list[Fact] = []
        sources = CompiledSources(self._root)
        for line in self._built:
            if match := _PROBLEM.match(line):
                found.append(self._problem(match, sources))
            elif found and line.startswith("\t"):
                found[-1].data["notes"].append(line.strip())
        return found

    def _problem(self, match: re.Match, sources: CompiledSources) -> Fact:
        path = shown(resolve(match["file"], self._folder), self._root)
        row, column = max(int(match["line"]) - 1, 0), max(int(match["column"] or 1) - 1, 0)
        at = Position(row, sources.column(path, row, column, ()))
        return Fact("diagnostic", Location(path, Range(at, at)), SOURCE, None, match["message"], data={"severity": self._severity, "notes": [], "column": column})
