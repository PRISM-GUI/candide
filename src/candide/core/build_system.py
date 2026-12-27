"""Which build system a project has: the one whose plugin registered `<name>.model`."""

from __future__ import annotations

# The first one a project has is its own.
TITLES = {"platformio": "PlatformIO", "meson": "Meson", "cmake": "CMake", "cargo": "Cargo", "go": "Go", "fpga": "FPGA", "node": "Node", "arduino": "Arduino", "make": "Make"}
COMMANDS = (*(f"{name}." for name in TITLES), "mcu.")  # what the names of their commands start with
SET_UP = ("meson", "cmake")  # the user sets up their build folders
OF_C = (*SET_UP, "make")  # they compile C and C++: clang-tidy reads it, valgrind runs it
COMPILED = (*SET_UP, "cargo", "go", "make")  # they have programs to build, run, debug and profile
# One tool knows all of the project (plugins/toolchain.py): nothing to set up, tests read from the sources, and it runs
# what the project brings, so in a trusted folder only.
TOOLCHAINS = ("cargo", "go", "node", "make")
COUNT_LINES = ("cargo", "go", "node")  # their tests can say which lines they ran, when they are asked to
TRIED = (*SET_UP, "cargo", "go", "node")  # a test of theirs is run on the commits before, in a copy of the repository
WITH_TARGETS = (*COMPILED, "node")  # they have something to run
WITH_TESTS = (*WITH_TARGETS, "fpga", "platformio")
CHECKED = ("cargo", "go", *OF_C)  # with a linter: `<name>.check`
WIPED = (*SET_UP, "cargo", "make")  # what was built can be deleted, and built again
NO_BUILD = "Candide builds Meson, CMake, Cargo, Go, Node, Arduino, PlatformIO and FPGA projects, and those with a Makefile for C or C++, and this is none of them"
NOTHING_TO_BUILD = "There is nothing to build in this project"  # the same, for the status bar
NO_BUILD_FOLDER = "No build folder: set one up first"
NO_TARGETS = "The project has no program to run"


def build_system(core) -> str | None:
    """One of TITLES, or None for a project Candide cannot build."""
    names = {info.name for info in core.commands.list()}
    return next((name for name in TITLES if f"{name}.model" in names), None)


def build_command(core, action: str) -> str:
    """The project's own `build`, `test`, `cancel`...; Meson's name for it without a build system."""
    return f"{build_system(core) or 'meson'}.{action}"
