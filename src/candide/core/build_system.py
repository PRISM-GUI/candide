"""Which build system a project has: the one whose plugin registered `<name>.model`. And what each can do, said once: the menus, the panels
and the commands ask here. One described in a file (`plugins/declared_builds.py`) is added to them."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass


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
    "fpga": _can("FPGA", "tests"),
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
WITH_TARGETS = _Those("targets")  # they have something to run
WITH_TESTS = _Those("tests")
CHECKED = _Those("check")  # with a linter: `<name>.check`
WIPED = _Those("wipe")  # what was built can be deleted, and built again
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


def build_system(core) -> str | None:
    """One of names(), or None for a project Candide cannot build."""
    there = {info.name for info in core.commands.list()}
    return next((name for name in _KINDS if f"{name}.model" in there), None)


def build_command(core, action: str) -> str:
    """The project's own `build`, `test`, `cancel`...; Meson's name for it without a build system."""
    return f"{build_system(core) or 'meson'}.{action}"
