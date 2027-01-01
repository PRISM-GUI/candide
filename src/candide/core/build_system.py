"""Which build system a project has: the one whose plugin registered `<name>.model`. And what each can do, said once: the menus, the panels
and the commands ask here. One described in a file (`plugins/declared_builds.py`) is added to them."""

from __future__ import annotations

import fnmatch
import itertools
import re
from collections.abc import Collection, Iterator
from dataclasses import dataclass

from candide.core.languages import Languages


@dataclass(frozen=True)
class BuildKind:
    """What Candide can do with the projects of a build system."""

    title: str
    can: frozenset[str] = frozenset()


def _can(title: str, words: str = "") -> BuildKind:
    return BuildKind(title, frozenset(words.split()))


# The first one a project has is its own.
_KINDS: dict[str, BuildKind] = {
    "platformio": _can("PlatformIO", "tests"),
    "meson": _can("Meson", "folders c programs targets tests tried check wipe"),
    "cmake": _can("CMake", "folders c programs targets tests tried check wipe"),
    "cargo": _can("Cargo", "toolchain programs targets tests counts tried check wipe"),
    "go": _can("Go", "toolchain programs targets tests counts tried check"),
    "fpga": _can("FPGA", "tests shares"),
    "node": _can("Node", "toolchain targets tests counts tried"),
    "arduino": _can("Arduino"),
    "make": _can("Make", "toolchain c programs targets tests check wipe"),
}


class _Those(Collection):
    """The names of the build systems that can do `what`, those added later too."""

    def __init__(self, what: str):
        self._what = what

    def __contains__(self, name: object) -> bool:
        return name in _KINDS and self._what in _KINDS[name].can

    def __iter__(self) -> Iterator[str]:
        return (name for name, kind in _KINDS.items() if self._what in kind.can)

    def __len__(self) -> int:
        return sum(1 for _name in self)


SET_UP = _Those("folders")  # the user sets up their build folders
OF_C = _Those("c")  # they compile C and C++: clang-tidy reads it, valgrind runs it
COMPILED = _Those("programs")  # they have programs to build, run, debug and profile
# One tool knows all of the project (plugins/toolchain.py): nothing to set up, tests read from the sources, and it runs
# what the project brings, so in a trusted folder only.
TOOLCHAINS = _Those("toolchain")
COUNT_LINES = _Those("counts")  # their tests can say which lines they ran, when they are asked to
TRIED = _Those("tried")  # a test of theirs is run on the commits before, in a copy of the repository
_SHARES = _Those("shares")  # without build folders: the one in use is that of the build system beside it, if any
WITH_TARGETS = _Those("targets")  # they have something to run
WITH_TESTS = _Those("tests")
CHECKED = _Those("check")  # with a linter: `<name>.check`
WIPED = _Those("wipe")  # what was built can be deleted, and built again
_AT_THE_TOP = ("meson.build", "CMakeLists.txt")  # one of them there builds the project, and not only a folder below
# The files at a project's root that say how it is built, by the language they are written in. Each build system of the
# project, not only the one Candide builds with, has its files' language server, which starts with the project. Only
# those of a build system of the table above: a pyproject.toml is a Python project's, whose environment is offered first.
BUILD_FILES = {
    "CMakeLists.txt": "cmake",
    "meson.build": "meson",
    "Cargo.toml": "toml",
    "package.json": "json",
}


def build_file_languages(files: Collection[str]) -> dict[str, str]:
    """By language, the first build file of the project's root written in it: `files` are the project's, as its
    workspace lists them."""
    found: dict[str, str] = {}
    for name, language in BUILD_FILES.items():
        if name in files:
            found.setdefault(language, name)
    return found


def languages_to_serve(files: Collection[str], languages: Languages) -> dict[str, str]:
    """The same, and those the settings count as code, by their first file wherever it is."""
    found = build_file_languages(files)
    for name in languages.primary:
        if name not in found and (path := _first_file(files, languages, name)):
            found[name] = path
    return found


def _first_file(files: Collection[str], languages: Languages, name: str) -> str | None:
    """Asked at each change of the project's files: its own patterns first, which one search of each name answers."""
    may_be = re.compile("|".join(map(fnmatch.translate, languages.get(name).patterns)), re.IGNORECASE).match
    of_it = (path for path in files if may_be(path.rpartition("/")[2]) and languages.for_path(path).name == name)
    return min(of_it, key=lambda path: (path.count("/"), path), default=None)


# The languages a project of theirs is about, however few of its files are in them.
_ABOUT = {"fpga": ("verilog", "vhdl")}


def languages_it_is_about(core) -> frozenset[str]:
    return frozenset(language for name in build_systems(core) for language in _ABOUT.get(name, ()))


NO_BUILD = "Candide knows no way to build this project: none of its build systems has a file here"
NOTHING_TO_BUILD = "There is nothing to build in this project"  # the same, for the status bar
NO_BUILD_FOLDER = "No build folder: set one up first"
NO_TARGETS = "The project has no program to run"


def add(name: str, kind: BuildKind) -> None:
    """After those there are: a project that has both is the other's."""
    _KINDS[name] = kind


def names() -> tuple[str, ...]:
    return tuple(_KINDS)


def title_of(name: str) -> str:
    return _KINDS[name].title


def of_builds() -> tuple[str, ...]:
    """What the names of their commands start with."""
    return (*(f"{name}." for name in _KINDS), "mcu.")


def build_systems(core) -> list[str]:
    """Those the project has, its own first. Meson or CMake in a folder below an FPGA's design builds a part of it, as its firmware."""
    there = {info.name for info in core.commands.list()}
    found = [name for name in _KINDS if f"{name}.model" in there]
    above = [name for name in found if name not in SET_UP]
    if "fpga" in above and found[0] in SET_UP and not any((core.workspace.root / file).is_file() for file in _AT_THE_TOP):
        return [*above, *(name for name in found if name in SET_UP)]
    return found


def build_system(core) -> str | None:
    """One of names(), or None for a project Candide cannot build."""
    return next(iter(build_systems(core)), None)


def with_folders(core) -> str | None:
    """The one whose build folder is in use: its own build system, or the one beside it when that has none."""
    found = build_systems(core)
    return next((name for name in found if name not in _SHARES), next(iter(found), None))


def built_before(core, name: str) -> bool:
    """Whether a build system that goes before `name` builds the project: all others do, for one that is not of the table."""
    found = build_systems(core)
    return any(each in found for each in itertools.takewhile(lambda each: each != name, _KINDS))


def build_command(core, action: str) -> str:
    """The project's own `build`, `test`, `cancel`...; Meson's name for it without a build system."""
    return f"{build_system(core) or 'meson'}.{action}"
