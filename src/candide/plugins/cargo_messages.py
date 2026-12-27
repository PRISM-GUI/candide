"""What cargo says with --message-format=json: a line of JSON for each problem, with what rustc would have printed, and for
each thing made. The rest is text."""

from __future__ import annotations

import json
import pathlib
import re

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_output import SOURCE, resolve, shown

FORMAT = "--message-format=json-diagnostic-rendered-ansi"
PROGRESS = {"CARGO_TERM_PROGRESS_WHEN": "always", "CARGO_TERM_PROGRESS_WIDTH": "80"}  # it says how many there are nowhere else
_BARS = re.compile(r"(?:.*\r)?(?:\x1b\[\d+m)* *Building(?:\x1b\[0m)? \[=*>? *\] (?P<done>\d+)/(?P<all>\d+)[^\r]*\r(?:\x1b\[K)?")  # drawn over each other, before the line
_STARTS = re.compile(r"(?:\x1b\[\d+m)* *Compiling\b")
_MANIFEST = "Cargo.toml"
_SEVERITIES = {"error": "error", "error: internal compiler error": "error", "warning": "warning"}
_SUMMARY = re.compile(r"^(aborting due to|\d+ warnings? emitted|could not compile|build failed)")
# What cargo itself says: a manifest it cannot read, a build script that failed.
_CARGO_ERROR = re.compile(r"^error(?:\[\w+\])?: (?P<message>.+)$")
_ARROW = re.compile(r"^\s*--> (?P<file>.+?):(?P<line>\d+):(?P<column>\d+)$")
_NOT_A_PROBLEM = re.compile(r"^error: (?:\d+ targets? failed|(?:doc)?test failed|could not compile)")


class Messages:
    """One run of cargo, fed line by line. `named_from`: the folder its paths are relative to."""

    def __init__(self, named_from: pathlib.Path, root: pathlib.Path):
        self._named_from, self._root = named_from, root
        self.programs: dict[pathlib.Path, dict] = {}  # each one made -> its artifact, as cargo tells it
        self.compiled = False  # something was not there already
        self._found: dict[tuple, Fact] = {}
        self._count = ""  # "[12/80] ", as ninja's

    def read(self, line: str) -> list[str]:
        """What to show of it."""
        if bars := _BARS.match(line):
            self._count, line = f"[{bars['done']}/{bars['all']}] ", line[bars.end() :]
        if self._count and _STARTS.match(line):
            return [self._count + line]
        try:
            return [line] if (said := _json(line)) is None else self._shown(said)
        except (KeyError, TypeError, ValueError, AttributeError, RecursionError):  # a test that prints alike
            return [line]

    def _shown(self, said: dict) -> list[str]:
        match said.get("reason"):
            case "compiler-message":
                return self._problem(said["message"])
            case "compiler-artifact":
                self.compiled = self.compiled or not said.get("fresh")
                if program := said.get("executable"):
                    self.programs[pathlib.Path(program)] = said
        return []

    def problems(self, failed: bool, text: list[str]) -> list[Fact]:
        """`text`: the lines shown, without their colours. Cargo's own error counts when rustc had none."""
        found = list(self._found.values())
        if failed and not any(fact.data["severity"] == "error" for fact in found):
            found += self._cargos_own(text)
        return found

    def _problem(self, message: dict) -> list[str]:
        severity = _SEVERITIES.get(message["level"])
        if severity is not None and not _SUMMARY.match(message["message"]):
            fact = self._fact(message, severity)
            self._found.setdefault((fact.location, fact.message), fact)  # the library, and again for its tests
        return (message.get("rendered") or message["message"]).rstrip("\n").split("\n")

    def _fact(self, message: dict, severity: str) -> Fact:
        span = next((span for span in message["spans"] if span["is_primary"]), None)
        code = (message.get("code") or {}).get("code", "")
        label = f": {span['label']}" if span and span.get("label") and severity == "error" else ""
        said = message["message"].strip() + label + (f" [{code}]" if code else "")
        path, at, column = self._place(self._ours(span)) if span else (_MANIFEST, Range(Position(0, 0), Position(0, 0)), 0)
        notes = [note for child in message["children"] if (note := self._note(child))]
        return _problem(path, at, said, severity, column, notes)

    def _ours(self, span: dict) -> dict:
        """Where the project calls the macro, for what is in one of somebody else's."""
        while (expansion := span.get("expansion")) and not resolve(span["file_name"], self._named_from).is_relative_to(self._root):
            span = expansion["span"]
        return span

    def _place(self, span: dict) -> tuple[str, Range, int]:
        path = shown(resolve(span["file_name"], self._named_from), self._root)
        lines = [each["text"] for each in span["text"]] or [""]
        first, last = span["column_start"] - 1, span["column_end"] - 1
        begin = Position(span["line_start"] - 1, _units(lines[0], first))
        return path, Range(begin, Position(span["line_end"] - 1, _units(lines[-1], last))), first

    def _note(self, child: dict) -> str:
        """As a compiler's own notes are kept."""
        span = next(iter(child["spans"]), None)
        if span is None:
            return child["message"]
        replacement = f": `{span['suggested_replacement'].strip()}`" if (span.get("suggested_replacement") or "").strip() else ""
        path = shown(resolve(span["file_name"], self._named_from), self._root)
        return f"{path}:{span['line_start']}:{span['column_start']}: {child['message']}{replacement}"

    def _cargos_own(self, text: list[str]) -> list[Fact]:
        for number, line in enumerate(text):
            match = _CARGO_ERROR.match(line)
            if match is None or _NOT_A_PROBLEM.match(line):
                continue
            arrow = next(filter(None, map(_ARROW.match, text[number + 1:])), None)
            place = shown(resolve(arrow["file"], self._named_from), self._root) if arrow else _MANIFEST
            row, column = (int(arrow["line"]) - 1, int(arrow["column"]) - 1) if arrow else (0, 0)
            at = Position(max(row, 0), max(column, 0))
            return [_problem(place, Range(at, at), match["message"], "error", column, [])]
        return []


def _problem(path: str, at: Range, message: str, severity: str, column: int, notes: list[str]) -> Fact:
    return Fact("diagnostic", Location(path, at), SOURCE, None, message, data={"severity": severity, "notes": notes, "column": column})


def _units(line: str, letters: int) -> int:
    """The editor counts UTF-16 units, rustc letters."""
    return sum(2 if ord(letter) > 0xFFFF else 1 for letter in line[:letters]) + max(letters - len(line), 0)


def _json(line: str) -> dict | None:
    if not line.startswith('{"reason":'):
        return None
    return json.loads(line)
