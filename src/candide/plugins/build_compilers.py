"""The compilers of C and C++ that a build folder of Meson or CMake was set up with."""

from __future__ import annotations

import json
import pathlib
import platform
import re
from collections.abc import Callable

from candide.core.compile_flags import is_compiler
from candide.core.programs import find

_CMAKE = re.compile(r"^CMAKE_C(?:XX)?_COMPILER:\w+=(.+)$", re.MULTILINE)
_CMAKE_FOUND = re.compile(r'^set\(CMAKE_C(?:XX)?_COMPILER "(.+)"\)$', re.MULTILINE)  # a toolchain file's too
_MACHINE = re.compile(r"(?P<cpu>\w+)-(?:[\w.]+-)*?(?:gcc|g\+\+|cc|c\+\+)(?:-[\d.]+)?(?:\.exe)?")  # sparc-rtems-gcc

_COMMAND = re.compile(r'"command": ?"([^"\\\s]{1,500}) (?:([^"\\\s]{1,500}) )?')

ReadFile = Callable[[pathlib.Path], str | None]


def compilers_said(folder: pathlib.Path, read: ReadFile) -> list[str]:
    return [
        *_CMAKE.findall(read(folder / "CMakeCache.txt") or ""),
        *(name for file in sorted(folder.glob("CMakeFiles/*/CMakeC*Compiler.cmake")) for name in _CMAKE_FOUND.findall(read(file) or "")),
        *_of_meson(read(folder / "meson-info" / "intro-compilers.json")),
        *_of_commands(read(folder / "compile_commands.json") or ""),
    ]


def _of_commands(text: str) -> list[str]:
    """A project that names its compiler after CMake's project() has another one in the cache. It may come after ccache."""
    begins = {" ".join(match.groups("")) for match in _COMMAND.finditer(text)}
    return sorted({word for begin in begins for word in begin.split() if is_compiler(pathlib.PurePath(word).name)})


def for_another_machine(folder: pathlib.Path, read: ReadFile) -> list[str]:
    """Those whose name says a processor or a system that is not this computer's, by their whole path."""
    found = (find(name) for name in compilers_said(folder, read) if _is_foreign(pathlib.PurePath(name).name))
    return sorted({path for path in found if path})


def _is_foreign(name: str, here: str = "") -> bool:
    """This computer's may have its own: x86_64-redhat-linux-gcc."""
    said = _MACHINE.fullmatch(name)
    here = here or f"{platform.machine()}-{platform.system()}".lower()
    cpu, _, system = here.partition("-")
    return said is not None and is_compiler(name) and not (said["cpu"] == cpu and system in name)


def _of_meson(text: str | None) -> list[str]:
    try:
        commands = [compiler["exelist"] for compiler in json.loads(text or "{}")["host"].values()]
        return [word for command in commands for word in command if is_compiler(pathlib.PurePath(word).name)]  # after ccache
    except (ValueError, KeyError, TypeError):
        return []
