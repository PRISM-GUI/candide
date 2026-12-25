"""The user's programs that run now: the debugger can join one."""

from __future__ import annotations

import itertools
import os
import pathlib
import re
import shlex
import sys
from dataclasses import dataclass

import psutil

from candide.core.commands import CALLER

_SCOPE = pathlib.Path("/proc/sys/kernel/yama/ptrace_scope")
_PYTHON = re.compile(r"python[\d.]*t?(\.exe)?", re.IGNORECASE)


@dataclass(frozen=True)
class Running:
    pid: int
    command: list[str]
    started: float
    near: bool = False  # it is the project's, or works on it

    @property
    def is_python(self) -> bool:
        return _PYTHON.fullmatch(os.path.basename(self.command[0])) is not None

    @property
    def name(self) -> str:
        """Without what it was given: that may be private."""
        program = os.path.basename(self.command[0])
        if not self.is_python:
            return program
        options = list(itertools.takewhile(lambda word: word.startswith("-") and word not in ("-m", "-c"), self.command[1:]))
        rest = self.command[1 + len(options) :]
        if not rest or rest[0] == "-c":
            return program
        return os.path.basename(rest[1] if rest[0] == "-m" and len(rest) > 1 else rest[0])

    @property
    def text(self) -> str:
        return " ".join([os.path.basename(self.command[0]), *map(shlex.quote, self.command[1:])])


def running(root: pathlib.Path) -> list[Running]:
    """Those of this project first, the newest first. Not Candide, nor what it was started from: they would stand still."""
    own = psutil.Process()
    left_out = {own.pid, *(parent.pid for parent in own.parents())}
    found = [_read(each, root) for each in psutil.process_iter() if each.pid not in left_out]
    return sorted((each for each in found if each is not None), key=lambda each: (not each.near, -each.started))


def find(pid: int, root: pathlib.Path) -> Running | None:
    return next((each for each in running(root) if each.pid == pid), None)


def executable(pid: int) -> str | None:
    """The file it runs from; None when that is not told."""
    try:
        return psutil.Process(pid).exe() or None
    except (psutil.Error, OSError):
        return None


def is_started_here(pid: int) -> bool:
    """Whether Candide started it, or a program Candide started did."""
    return any(each.pid == pid for each in psutil.Process().children(recursive=True))


def not_for_an_agent(pid: int) -> str:
    """Why an agent that calls may not look into it, "" when it may, or when the user asks."""
    if CALLER.get() is None or is_started_here(pid):
        return ""
    return f"{pid} was not started from this window: only the user can look into it"


def refusal() -> str:
    """Why no program may be joined on this system, "" when one may be."""
    try:
        scope = int(_SCOPE.read_text()) if sys.platform == "linux" else 0
    except (OSError, ValueError):
        return ""
    if scope == 0 or os.geteuid() == 0:
        return ""
    allow = " `sudo sysctl kernel.yama.ptrace_scope=0` allows it until the computer starts again." if scope < 3 else ""
    return f"This system lets no program look into one that runs already (kernel.yama.ptrace_scope is {scope}).{allow}"


def _read(process: psutil.Process, root: pathlib.Path) -> Running | None:
    """None: another user's, the system's own, or gone by now."""
    try:
        with process.oneshot():
            command = process.cmdline()
            if not command or process.username() != psutil.Process().username():
                return None
            return Running(process.pid, command, process.create_time(), _is_near(process, command, root))
    except (psutil.Error, OSError):
        return None


def _is_near(process: psutil.Process, command: list[str], root: pathlib.Path) -> bool:
    try:
        places = [process.cwd(), *command]
    except (psutil.Error, OSError):
        places = command
    return any(pathlib.Path(place).is_relative_to(root) for place in places)
