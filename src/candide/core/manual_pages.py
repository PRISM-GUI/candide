"""What `man` has on a function of C: the system's calls and the library's before a command of the same name (printf)."""

from __future__ import annotations

import os
import pathlib
import re
import subprocess

from candide.core import programs

_NAME = re.compile(r"[A-Za-z_]\w*(?:::\w+)*")
_SECTIONS = "2:3:3p:3type:7:5:1"
_WIDTH = "100"
_TWICE = re.compile(".\x08")  # a letter in bold is printed over itself
_PATIENCE = 20.0


class NoManualPage(ValueError):
    pass


def manual_page(name: str, root: pathlib.Path) -> str:
    """Its text. `root`: the project, whose own programs are not run for it."""
    if not _NAME.fullmatch(name):
        raise NoManualPage(f"{name[:80]!r} is not the name of a function")
    if (program := programs.find("man", outside=[root])) is None:
        raise NoManualPage("The manual pages are not there: the command man is not installed")
    environment = {**os.environ, "MANWIDTH": _WIDTH, "MANPAGER": "cat", "PAGER": "cat"}
    try:
        done = subprocess.run(
            [program, "-S", _SECTIONS, name], capture_output=True, encoding="utf-8", errors="replace", env=environment, cwd=pathlib.Path.home(),
            stdin=subprocess.DEVNULL, timeout=_PATIENCE, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise NoManualPage(f"man did not answer: {error}") from error
    if not done.stdout.strip():
        raise NoManualPage(f"No manual page for {name}")
    return _TWICE.sub("", done.stdout).strip("\n")
