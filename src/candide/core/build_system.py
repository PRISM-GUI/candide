"""Which build system a project has: the one whose plugin registered `<name>.model`."""

from __future__ import annotations

TITLES = {"meson": "Meson", "cmake": "CMake", "fpga": "FPGA"}
NO_BUILD = "Candide builds Meson and CMake projects, and this is neither"
NO_BUILD_FOLDER = "No build folder: set one up first"
NO_TARGETS = "The project has no program to run"


def build_system(core) -> str | None:
    """"meson", "cmake", or None for a project Candide cannot build."""
    names = {info.name for info in core.commands.list()}
    return next((name for name in TITLES if f"{name}.model" in names), None)


def build_command(core, action: str) -> str:
    """The project's own `build`, `test`, `cancel`...; Meson's name for it without a build system."""
    return f"{build_system(core) or 'meson'}.{action}"
