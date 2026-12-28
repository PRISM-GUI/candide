"""GCC, clang and MSVC output as facts (`file:line:col: error: message`, `file(line,col): error C2065: message`), notes kept with their error."""

import collections
import os
import pathlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.workspace import is_vendored
from candide.plugins.command_errors import command_facts
from candide.plugins.compiler_column import CompiledSources
from candide.plugins.link_facts import link_facts

SOURCE = "meson.build"

_DRIVE = r"(?:[A-Za-z]:(?=[\\/]))?"
_AS_ERRORS = dict.fromkeys(("fatal error", "internal compiler error", "sorry, unimplemented"), "error")
COMPILER_LINE = re.compile(
    rf"^(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)? "
    r"(?P<severity>[Ff]atal error|internal compiler error|sorry, unimplemented|[Ee]rror|[Ww]arning|note): (?P<message>.*)$"  # with capitals: GNU's assembler
)
MSVC_LINE = re.compile(
    rf"^(?P<file>{_DRIVE}[^:\s][^:]*)\((?P<line>\d+)(?:,(?P<col>\d+))?\)\s?: "
    r"(?P<severity>fatal error|error|warning|note)(?: (?P<code>[A-Z]+\d+))?: (?P<message>.*)$"
)


# gfortran's: the place alone on its line, the source, then what is wrong.
_FORTRAN_PLACE = re.compile(rf"^(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+)(?:-\d+)?:$")
_FORTRAN_SAID = re.compile(r"^(?P<severity>Fatal Error|Error|Warning): (?P<message>.*)$")


# What GCC writes before an error in a template or in an inlined function.
_LED_TO = re.compile(rf"^(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+):\s+(?P<said>(?:recursively )?required (?:from|by) .*)$")
_INLINED = re.compile(rf"^\s+(?P<said>inlined from .*) at (?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+)[:,]$")
_STARTS_ANEW = re.compile(r"^(?:\S.*: )?(?:In (?!file included)|At )\S.*[:,]$|^\[|^FAILED: |^g?make\b")  # or another file is compiled
_BULLET = re.compile(r"^\s+[\u2022*] (?P<said>.+)$")
_BULLETS_PLACE = re.compile(rf"^\s+(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+):\s*$")
_SAYS_NOTHING = re.compile(r"^there (?:is|are) \d+ candidates?$|: In [^:]+ of ")
_GIVEN = re.compile(rf"^(?:\{{standard input\}}|{_DRIVE}[^:]*\bcc\w+\.s):\d+: (?P<said>(?:Error|Warning): .*)$")
_COMPILED = re.compile(r"(?:^|\s)(\S+\.(?:c|cc|cpp|cxx|c\+\+|C))(?=\s|$)")
_MOST_NOTES = 40
MOST_OF_A_KIND = 2_000  # errors, and warnings: an assembler given a library by mistake says 100,000


def _match(line: str) -> re.Match | None:
    return COMPILER_LINE.match(line) or MSVC_LINE.match(line)


def _message(match: re.Match) -> str:
    code = match.groupdict().get("code")
    return f"{match['message']} [{code}]" if code else match["message"]  # as GCC and clang end theirs


def location_of(
    line: str, build_folder: pathlib.Path, root: pathlib.Path
) -> tuple[str, int, int] | None:
    """Where a compiler line points: a workspace path (absolute outside it), 0-based line and column."""
    match = _match(line)
    if match is None:
        return None
    return _place(match, build_folder, root)


def diagnostics(
    lines: Iterable[str], build_folder: pathlib.Path, root: pathlib.Path
) -> list[Fact]:
    """The errors and warnings in a build's output; a note joins the diagnostic above it. `column`
    in a fact's data is the compiler's own, from 0, its location's the editor's."""
    facts: list[Fact] = []
    lines, sources = _of_the_assembler(_in_one_line(lines)), CompiledSources(root)
    led_to: list[Note] = []  # the places that led to the next one, and in a library to those after it
    told = too_many = False
    counts: collections.Counter[str] = collections.Counter()
    for number, line in enumerate(lines):
        if led := _LED_TO.match(line) or _INLINED.match(line):
            path, row, column = _place(led, build_folder, root)
            shown_under = lines[number + 1 : number + 3]
            led_to = [*([] if told else led_to), Note(path, row, column, led["said"], sources.column(path, row, column, shown_under))]
            told = False
            continue
        if _STARTS_ANEW.search(line):
            led_to = []
        match = _match(line)
        if match is None:
            if facts and (note := _bulleted(lines, number, build_folder, root)):
                _add_notes(facts[-1], [note])
            continue
        severity = _AS_ERRORS.get(match["severity"].lower(), match["severity"].lower())
        counts[severity] += 1
        if severity != "note":
            too_many = counts[severity] > MOST_OF_A_KIND
        if too_many:
            continue  # with its notes
        path, row, column = _place(match, build_folder, root)
        is_msvc = "code" in match.groupdict()  # it counts letters
        shown_under = lines[number + 1 : number + 3]
        if severity == "note":
            if facts:
                note = Note(path, row, column, match["message"], column if is_msvc else sources.column(path, row, column, shown_under))
                _add_notes(facts[-1], [note])
                if "in instantiation of" in note.said:  # clang says it after the error
                    facts[-1] = _where_it_comes_from(facts[-1], [note])
            continue
        at = Position(row, column if is_msvc else sources.column(path, row, column, shown_under))
        fact = Fact(
            kind="diagnostic",
            location=Location(path, Range(at, at)),
            source=SOURCE,
            version=None,
            message=_message(match),
            data={
                "severity": severity,
                "notes": [],
                "column": column,
            },
        )
        if told and (_is_own(path) or any(note.said.startswith("inlined") for note in led_to)):  # GCC says anew what is inlined
            led_to = []
        _add_notes(fact, led_to)
        facts.append(_where_it_comes_from(fact, led_to))
        told = True
    return [*_each_once(facts), *command_facts(lines, build_folder, root, SOURCE), *link_facts(lines, build_folder, root, SOURCE)]


@dataclass(frozen=True)
class Note:
    path: str
    line: int  # from 0, as the column
    column: int
    said: str
    editor_column: int | None = None  # the same column as the editor counts it, when that is known

    def __str__(self) -> str:
        return f"{self.path}:{self.line + 1}:{self.column + 1}: {self.said}" if self.path else self.said


def _each_once(facts: list[Fact]) -> list[Fact]:
    """A file that several programs compile, or a header, says the same each time."""
    first: dict[tuple, Fact] = {}
    for fact in facts:
        first.setdefault((fact.location, fact.data["severity"], fact.message), fact)
    return list(first.values())


def _add_notes(fact: Fact, notes: Iterable[Note]) -> None:
    there = fact.data["notes"]
    for note in notes:
        if len(there) < _MOST_NOTES and str(note) not in there:
            there.insert(0 if note.said.startswith("error: ") else len(there), str(note))  # why a template cannot be used, among pages


def _where_it_comes_from(fact: Fact, led_to: list[Note]) -> Fact:
    """A template of a library that fails is an error of the project's line that uses it: the library's place is a note."""
    if _is_own(fact.location.path):
        return fact
    used = next((note for note in led_to if _is_own(note.path)), None)
    if used is None:
        return fact
    start = fact.location.range.start
    data = {**fact.data, "column": used.column, "notes": [f"{fact.location.path}:{start.line + 1}:{start.character + 1}: here", *fact.data["notes"]]}
    at = Position(used.line, used.column if used.editor_column is None else used.editor_column)
    return replace(fact, location=Location(used.path, Range(at, at)), data=data)


def _is_own(path: str) -> bool:
    return not pathlib.PurePath(path).is_absolute() and not is_vendored(path)


def _bulleted(lines: list[str], number: int, build_folder: pathlib.Path, root: pathlib.Path) -> Note | None:
    """A note as GCC 15 and later write it: a bullet, and its place on the next line when it has one."""
    match = _BULLET.match(lines[number])
    if match is None or _SAYS_NOTHING.search(match["said"]):
        return None
    place = _BULLETS_PLACE.match(lines[number + 1]) if number + 1 < len(lines) else None
    return Note(*(_place(place, build_folder, root) if place else ("", 0, 0)), match["said"])


def _in_one_line(lines: Iterable[str]) -> list[str]:
    """gfortran's messages as GCC gives the others: a line each, with their (first) place."""
    joined, place = [], None
    for line in lines:
        if at := _FORTRAN_PLACE.match(line):
            place = place or at
        elif place is not None and (said := _FORTRAN_SAID.match(line)):
            joined.append(f"{place['file']}:{place['line']}:{place['col']}: {said['severity'].lower()}: {said['message']}")
            place = None
        else:
            joined.append(line)
    return joined


def _of_the_assembler(lines: list[str]) -> list[str]:
    """What it says of the text a compiler gave it, a file already gone, said of the source: which line is not known."""
    if not any(_GIVEN.match(line) for line in lines):
        return lines
    said, source = [], ""
    for line in lines:
        if " -c " in line and (compiled := _COMPILED.search(line)):
            source = compiled[1]
        given = _GIVEN.match(line)
        said.append(f"{source}:1: {given['said']}, in the assembly made of this file" if given and source else line)
    return said


def resolve(file: str, build_folder: pathlib.Path) -> pathlib.PurePath:
    """The file as an absolute normalised path, a relative name being taken from the build folder."""
    # Ninja prints paths relative to the build folder. normpath, not resolve: no disk access,
    # so a remote runner's paths work the same.
    return pathlib.PurePath(os.path.normpath(build_folder / file))


def shown(path: pathlib.PurePath, root: pathlib.Path) -> str:
    """The path as shown in the workspace: relative to the root, or absolute when outside it."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()  # outside the workspace (a system header): kept absolute


def _place(match: re.Match, build_folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int, int]:
    path = shown(resolve(match["file"], build_folder), root)
    return path, int(match["line"]) - 1, max(int(match["col"] or 1) - 1, 0)
