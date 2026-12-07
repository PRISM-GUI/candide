"""GCC and clang output as facts: `file:line:col: error: message`, notes kept with their error."""

import os
import pathlib
import re
from collections.abc import Iterable

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range

SOURCE = "meson.build"

# simplify: MSVC's "file(line): error C1234" is not read; add it with Windows.
COMPILER_LINE = re.compile(
    r"^(?P<file>[^:\s][^:]*):(?P<line>\d+):(?:(?P<col>\d+):)? "
    r"(?P<severity>fatal error|error|warning|note): (?P<message>.*)$"
)


def location_of(
    line: str, build_folder: pathlib.Path, root: pathlib.Path
) -> tuple[str, int, int] | None:
    """Where a compiler line points: a workspace path (absolute outside it), 0-based line and column."""
    match = COMPILER_LINE.match(line)
    if match is None:
        return None
    return _place(match, build_folder, root)


def diagnostics(
    lines: Iterable[str], build_folder: pathlib.Path, root: pathlib.Path
) -> list[Fact]:
    """The errors and warnings in a build's output; a note joins the diagnostic above it."""
    facts: list[Fact] = []
    for line in lines:
        match = COMPILER_LINE.match(line)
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
        at = Position(row, column)
        facts.append(
            Fact(
                kind="diagnostic",
                location=Location(path, Range(at, at)),
                source=SOURCE,
                version=None,
                message=match["message"],
                data={"severity": "error" if severity == "fatal error" else severity, "notes": []},
            )
        )
    return facts


def resolve(file: str, build_folder: pathlib.Path) -> pathlib.PurePosixPath:
    """The file as an absolute normalised path, a relative name being taken from the build folder."""
    # Ninja prints paths relative to the build folder. normpath, not resolve: no disk access,
    # so a remote runner's paths work the same.
    return pathlib.PurePosixPath(os.path.normpath(build_folder / file))


def shown(path: pathlib.PurePosixPath, root: pathlib.Path) -> str:
    """The path as shown in the workspace: relative to the root, or absolute when outside it."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()  # outside the workspace (a system header): kept absolute


def _place(match: re.Match, build_folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int, int]:
    # simplify: the compiler's column counts bytes; taken as UTF-16 units, off on non-ASCII lines.
    path = shown(resolve(match["file"], build_folder), root)
    return path, int(match["line"]) - 1, max(int(match["col"] or 1) - 1, 0)
