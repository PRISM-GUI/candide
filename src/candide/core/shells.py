"""The shell a terminal starts with: the one the user chose, else the system's own."""

from __future__ import annotations

import os
import pathlib
import sys
from collections.abc import Mapping

from candide.core import programs

_ON_WINDOWS = ("pwsh", "powershell", "cmd")  # the first one there is the system's own
_ELSEWHERE = ("bash", "zsh", "fish", "nu", "pwsh")


def installed(project: pathlib.Path, platform: str = sys.platform) -> list[str]:
    names = _ON_WINDOWS if platform == "win32" else _ELSEWHERE
    return [name for name in names if programs.find(name, outside=[project])]


def command(
    chosen: str, project: pathlib.Path, platform: str = sys.platform, environment: Mapping[str, str] = os.environ
) -> list[str]:
    """`chosen`: a name or a path. One that is not there any more, or that `project` brought, leaves its place to the
    system's own."""
    found = programs.find(chosen, outside=[project]) if chosen else None
    shell = found or (_own_on_windows(project, environment) if platform == "win32" else environment.get("SHELL") or "/bin/sh")
    return [shell, *_options(name_of(shell), platform)]


def name_of(shell: str) -> str:
    """For its tab: `pwsh`, not `pwsh.EXE`."""
    name = shell.replace("\\", "/").rpartition("/")[2]
    return name[:-4] if name.lower().endswith(".exe") else name


def _own_on_windows(project: pathlib.Path, environment: Mapping[str, str]) -> str:
    found = (programs.find(name, outside=[project]) for name in _ON_WINDOWS)
    # The PATH may be broken; Windows is there.
    return next(filter(None, found), None) or environment.get("SystemRoot", "C:\\Windows") + "\\System32\\cmd.exe"


def _options(name: str, platform: str) -> list[str]:
    if platform == "darwin":
        return ["-l"]  # as each system's own terminals do
    return ["-NoLogo"] if platform == "win32" and name.lower() in ("pwsh", "powershell") else []
