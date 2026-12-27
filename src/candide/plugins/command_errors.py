"""What a compiler says of the command it was given, with no source nor line: `arm-none-eabi-g++: error: unrecognized command-line option
'-pthread'`. The same is said again of each file: it is told once, where a build file of the project writes the option, else on the first file."""

from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Iterable

from candide.core.compile_flags import is_compiler
from candide.core.facts import Fact
from candide.core.files import is_own_file, read_regular
from candide.core.location import Location, Position, Range
from candide.plugins.link_facts import BUILD_FILES, files_of

_SAID = re.compile(r"^(?P<program>[^\s:][^:]*|[A-Za-z]:[^:]+): (?:fatal )?error: (?P<message>.+)$")
_COMPILED = re.compile(r"(?:^|\s)(\S+\.(?:c|cc|cpp|cxx|c\+\+|C|S|s|m|mm))(?=\s|$)")
_OF_THE_LINKER = ("linker command failed", "ld returned")  # it said why above
_OPTION = re.compile(r"(?:option|argument):? ['\u2018](?P<option>-[^'\u2019]+)['\u2019]")
_OPTIONS_IN = (".cmake", ".ini", ".mk", ".txt", ".cross", ".native")  # a machine file has any name
_MOST_BYTES = 1 << 20


def command_facts(lines: Iterable[str], build_folder: pathlib.Path, root: pathlib.Path, source: str) -> list[Fact]:
    files: dict[str, dict[str, None]] = {}  # by what is said, in their order
    compiled = ""
    for line in lines:
        if " -o " in line:
            found = _COMPILED.search(line) if " -c " in line else None
            compiled = found[1] if found else ""
        elif compiled and (said := _SAID.match(line)) and _is_compilers(said["program"]) and not said["message"].startswith(_OF_THE_LINKER):
            files.setdefault(said["message"], {})[compiled] = None
    return [_fact(message, [*named], build_folder, root, source) for message, named in files.items()]


def _is_compilers(program: str) -> bool:
    name = re.split(r"[/\\]", program)[-1]
    return is_compiler(name) or name in ("cc1", "cc1plus")


def _fact(message: str, files: list[str], build_folder: pathlib.Path, root: pathlib.Path, source: str) -> Fact:
    option = _OPTION.search(message)
    written = _written(option["option"], build_folder, root) if option else None
    path, line = written or (_shown(files[0], build_folder, root), 0)
    others = len(files) - 1
    first = pathlib.PurePosixPath(files[0]).name if written else "this file"
    said = f"{message} (the compiler, of the command for {first}{f' and {others} other' if others else ''}{'s' if others > 1 else ''})"
    at = Position(line, 0)
    return Fact("diagnostic", Location(path, Range(at, at)), source, None, said, data={"severity": "error", "notes": [], "column": 0})


def _shown(file: str, build_folder: pathlib.Path, root: pathlib.Path) -> str:
    whole = pathlib.PurePath(os.path.normpath(build_folder / file))
    return whole.relative_to(root).as_posix() if whole.is_relative_to(root) else whole.as_posix()


def _written(option: str, build_folder: pathlib.Path, root: pathlib.Path) -> tuple[str, int] | None:
    """The first line of the project's own build files that has it."""
    wanted = re.compile(rf"^[^#]*(?<![\w-]){re.escape(option)}(?![\w-])")
    for path in files_of(root, build_folder):
        if not (path.rpartition("/")[2] in BUILD_FILES or path.endswith(_OPTIONS_IN)) or not is_own_file(root, path):
            continue
        try:
            lines = read_regular(root / path, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace").splitlines()
        except (OSError, ValueError):
            continue
        if (number := next((number for number, line in enumerate(lines) if wanted.match(line)), None)) is not None:
            return path, number
    return None
