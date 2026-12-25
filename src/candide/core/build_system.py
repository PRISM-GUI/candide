"""Which build system a project has: the one whose plugin registered `<name>.model`."""

from __future__ import annotations

TITLES = {"meson": "Meson", "cmake": "CMake", "cargo": "Cargo", "fpga": "FPGA"}
SET_UP = ("meson", "cmake")  # the user sets up their build folders
COMPILED = (*SET_UP, "cargo")  # they have programs to build, run, debug and profile
NO_BUILD = "Candide builds Meson, CMake and Cargo projects, and this is none of them"
NO_BUILD_FOLDER = "No build folder: set one up first"
NO_TARGETS = "The project has no program to run"


def build_system(core) -> str | None:
    """"meson", "cmake", "cargo", "fpga", or None for a project Candide cannot build."""
    names = {info.name for info in core.commands.list()}
    return next((name for name in TITLES if f"{name}.model" in names), None)


def build_command(core, action: str) -> str:
    """The project's own `build`, `test`, `cancel`...; Meson's name for it without a build system."""
    return f"{build_system(core) or 'meson'}.{action}"
