"""GCC, clang and MSVC output as facts (`file:line:col: error: message`, `file(line,col): error C2065: message`), notes kept with their error."""

import os
import pathlib
import re
from collections.abc import Iterable

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.compiler_column import CompiledSources

SOURCE = "meson.build"

_DRIVE = r"(?:[A-Za-z]:(?=[\\/]))?"
COMPILER_LINE = re.compile(
    rf"^(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)? "
    r"(?P<severity>fatal error|error|warning|note): (?P<message>.*)$"
)
MSVC_LINE = re.compile(
    rf"^(?P<file>{_DRIVE}[^:\s][^:]*)\((?P<line>\d+)(?:,(?P<col>\d+))?\)\s?: "
    r"(?P<severity>fatal error|error|warning|note)(?: (?P<code>[A-Z]+\d+))?: (?P<message>.*)$"
)


# gfortran's: the place alone on its line, the source, then what is wrong.
_FORTRAN_PLACE = re.compile(rf"^(?P<file>{_DRIVE}[^:\s][^:]*):(?P<line>\d+):(?P<col>\d+)(?:-\d+)?:$")
_FORTRAN_SAID = re.compile(r"^(?P<severity>Fatal Error|Error|Warning): (?P<message>.*)$")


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
    lines, sources = _in_one_line(lines), CompiledSources(root)
    for number, line in enumerate(lines):
        match = _match(line)
        if match is None:
            continue
        path, row, column = _place(match, build_folder, root)
        severity = match["severity"]
        if severity == "note":
            if facts:
                facts[-1].data["notes"].append(
                    f"{match['file']}:{match['line']}:{match['col'] or 0}: {match['message']}"
                )
            continue
        is_msvc = "code" in match.groupdict()  # it counts letters
        shown_under = lines[number + 1 : number + 3]
        at = Position(row, column if is_msvc else sources.column(path, row, column, shown_under))
        facts.append(
            Fact(
                kind="diagnostic",
                location=Location(path, Range(at, at)),
                source=SOURCE,
                version=None,
                message=_message(match),
                data={
                    "severity": "error" if severity == "fatal error" else severity,
                    "notes": [],
                    "column": column,
                },
            )
        )
    return facts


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
