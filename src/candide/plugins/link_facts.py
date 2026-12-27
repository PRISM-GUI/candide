"""The linker's errors as facts of the build: each at the line of the project that uses what is missing. A linker often says no more than the
object or the last part of the file's name: the project's files are then looked into."""

from __future__ import annotations

import functools
import itertools
import os
import pathlib
import re
from collections.abc import Iterable, Iterator

from candide.core.facts import Fact
from candide.core.files import is_own_file, read_regular
from candide.core.location import Location, Position, Range
from candide.core.workspace import is_vendored
from candide.plugins.linker_output import LinkError, Place, last_name, link_errors

SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".C", ".m", ".mm", ".ino", ".s", ".S", ".f90", ".F90", ".f")
BUILD_FILES = ("meson.build", "CMakeLists.txt", "Makefile", "makefile", "GNUmakefile", "sketch.yaml")
_MOST_NAMES, _MOST_FILES, _MOST_BYTES = 50_000, 3_000, 1 << 20  # looked at, read, and of each
_MOST_USES = 20
_OBJECT_END = re.compile(r"\.(?:o|obj|lo)$")
_TARGET_FOLDER = re.compile(r"(?:^|/)(?:CMakeFiles/[^/]+\.dir|[^/]+\.p)/")  # CMake's and Meson's


def link_facts(lines: Iterable[str], build_folder: pathlib.Path, root: pathlib.Path, source: str) -> list[Fact]:
    errors = link_errors(lines)
    if not errors:
        return []
    project = _Project(build_folder, root)
    return [project.fact(error, source) for error in errors]


class _Project:
    """`root` as it is while one build is read."""

    def __init__(self, build_folder: pathlib.Path, root: pathlib.Path):
        self._build, self._root = build_folder, root
        self._texts: dict[str, list[str]] = {}

    def fact(self, error: LinkError, source: str) -> Fact:
        spots = list(dict.fromkeys(spot for place in error.places[:_MOST_USES] if (spot := self._spot(place, error.symbol)) is not None))
        own = [spot for spot in spots if not pathlib.PurePath(spot[0]).is_absolute() and not is_vendored(spot[0])]
        first = (own or [self._of_program(error.program)])[0]
        notes = [f"{path}:{line + 1}:1: here too" for path, line in spots if (path, line) != first]
        if error.is_missing and (there := self._defined(error.symbol)) is not None:
            notes.insert(0, f"{there[0]}:{there[1] + 1}:1: {_why_not_found(there[0], error.symbol)}")
        at = Position(first[1], 0)
        return Fact(
            kind="diagnostic", location=Location(first[0], Range(at, at)), source=source, version=None, message=error.message,
            data={"severity": "error", "notes": notes, "column": 0},
        )

    def _spot(self, place: Place, symbol: str) -> tuple[str, int] | None:
        """(path as in the project, line from 0) of one use; None when nothing says the file."""
        path = self._file(place)
        if path is None:
            return None
        return path, place.line - 1 if place.line else self._line(path, place.function, last_name(symbol))

    def _file(self, place: Place) -> str | None:
        if place.line or "/" in place.file or "\\" in place.file:
            said = pathlib.Path(os.path.normpath(self._build / place.file))
            if (inside := self._inside(said)) is not None:
                return inside
            if place.line and (pathlib.PurePath(place.file).is_absolute()):
                return said.as_posix()
        made = _TARGET_FOLDER.sub("/", "/" + _OBJECT_END.sub("", place.object.partition("(")[0].replace("\\", "/"))).strip("/")
        name = pathlib.PurePosixPath(place.file.replace("\\", "/")).name
        there = [path for path in self._sources if (path.rpartition("/")[2] == name if name else _is_made_of(path, made))]
        return max(there, key=lambda path: _alike(path, made), default=None)

    def _inside(self, path: pathlib.Path) -> str | None:
        try:
            inside = path.relative_to(self._root).as_posix()
        except ValueError:
            return None
        return inside if is_own_file(self._root, inside) else None

    @functools.cached_property
    def _sources(self) -> list[str]:
        # simplify: walked at each build that fails to link. Upgrade: the workspace's own list, which this pure caller does not have.
        return [path for path in files_of(self._root, self._build) if path.endswith(SOURCES)][:_MOST_FILES]

    def _text(self, path: str) -> list[str]:
        if path not in self._texts:
            try:
                self._texts[path] = read_regular(self._root / path, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace").splitlines()
            except (OSError, ValueError):
                self._texts[path] = []
        return self._texts[path]

    def _line(self, path: str, function: str, name: str) -> int:
        """The first line of `function` that has `name`; without it, of the file."""
        if not name or pathlib.PurePath(path).is_absolute():
            return 0
        lines, inside, wanted = self._text(path), re.compile(rf"\b{re.escape(last_name(function))}\s*\("), re.compile(rf"\b{re.escape(name.strip('~'))}\b")
        begins = next((number for number, line in enumerate(lines) if function and inside.search(line)), 0)
        order = [*range(begins, len(lines)), *range(begins)]
        return next((number for number in order if wanted.search(lines[number])), 0)

    def _defined(self, symbol: str) -> tuple[str, int] | None:
        """Where the project defines the function `symbol`, for one that the program was made without."""
        name = last_name(symbol)
        if not name or name == "main" or " for " in symbol:
            return None
        begins = re.compile(rf"^(?![ \t#/*]|return\b|else\b)[^=;(){{}}]*[\s*&:]{re.escape(name)}\s*\([^;{{]*(?:\{{|$)")
        for path in self._sources:
            lines = self._text(path)
            for number, line in enumerate(lines):
                if name in line and begins.match(line) and "{" in "".join(lines[number : number + 6]).partition(";")[0]:
                    return path, number
        return None

    def _of_program(self, program: str) -> tuple[str, int]:
        """Where the build file makes `program`, for what has no place of its own."""
        folder = pathlib.PurePosixPath(program.replace("\\", "/"))
        name = re.escape(re.sub(r"^lib|\.(?:exe|elf|so[\d.]*|dylib|dll|a)$", "", folder.name))
        places = [parent.as_posix() for parent in (folder.parent, pathlib.PurePosixPath("."))]
        for path in (f"{place}/{file}".removeprefix("./") for place in dict.fromkeys(places) for file in BUILD_FILES):
            if not is_own_file(self._root, path) or not (self._root / path).is_file():
                continue
            made = re.compile(rf"(?:executable|library|module|target)\w*\s*\(\s*['\"]?{name}\b", re.IGNORECASE)
            return path, next((number for number, line in enumerate(self._text(path)) if name and made.search(line)), 0)
        return BUILD_FILES[0], 0


def _why_not_found(path: str, symbol: str) -> str:
    if path.endswith((".c", ".C")) and "(" in symbol:  # only C++'s names have their arguments
        return "defined here, in C: C++ finds it when it is declared extern \"C\""
    if not path.endswith(".c") and "(" not in symbol:
        return "defined here, in C++: C finds it when it is declared extern \"C\""
    return "defined here: is this file among the sources of the program?"


def files_of(root: pathlib.Path, build: pathlib.Path) -> Iterator[str]:
    left = _MOST_NAMES
    for folder, folders, names in os.walk(root):
        inside = pathlib.Path(folder)
        folders[:] = sorted(name for name in folders if not name.startswith(".") and (inside / name != build or build == root) and not is_vendored(f"{name}/a"))
        for name in sorted(names):
            left -= 1
            yield (inside / name).relative_to(root).as_posix()
        if left < 0:
            return


def _is_made_of(path: str, made: str) -> bool:
    """Whether the object `made` is of `path`: src/a.cpp for src/a.cpp or src_a.cpp (Meson), src/a for make."""
    name = made.rpartition("/")[2]
    return bool(name) and (_flat(path).endswith(_flat(name)) or path.rpartition("/")[2].rpartition(".")[0] == name)


def _alike(path: str, made: str) -> int:
    """How long an end the two have in common, whatever is between their folders."""
    pairs = zip(reversed(_flat(path)), reversed(_flat(made)))
    return sum(1 for _same in itertools.takewhile(lambda pair: pair[0] == pair[1], pairs))


def _flat(path: str) -> str:
    return path.replace("/", "_")
