"""Debugging a program on its board: gdb, which the Debug panel drives as any debug adapter, starts OpenOCD, which holds the chip."""

from __future__ import annotations

import os
import pathlib
import shlex
import shutil
import subprocess
from collections.abc import Collection

from candide.core.languages import Debugger
from candide.core.programs import find
from candide.plugins.mcu_boards import Board, openocd_argv, probe_speed

_ARM_GDBS = ("arm-none-eabi-gdb", "arm-none-eabi-gdb-py3", "gdb-multiarch", "gdb")
_ARM_CHECK = 'python gdb.execute("set architecture armv7e-m"); gdb.parameter("may-call-functions"); import gdb.dap; print("candide: yes")'
# A condition whose operators are the program's own functions would call them; OpenOCD takes a while to answer first.
_SETTINGS = ("set may-call-functions off", "set remotetimeout 10")
# However gdb goes, the program runs by itself and OpenOCD ends.
_LEAVE = "foreach core [target names] {$core configure -event gdb-detach {reset run; shutdown}}"
_ASK_SECONDS = 20
_STOP_AT_A_FAULT = "foreach core [target names] {catch {$core cortex_m vector_catch hard_err}}"  # only where there is such a thing


def arm_gdb(outside: Collection[pathlib.Path] = ()) -> str | None:
    """The first that knows the ARM microcontrollers and speaks to an editor: some are made without Python, which that needs."""
    return next((path for name in _ARM_GDBS if (path := find(name, outside=outside)) and _is_one(path)), None)


def _is_one(gdb: str) -> bool:
    try:
        said = subprocess.run(
            [gdb, "-nx", "-batch", "-ex", _ARM_CHECK], stdin=subprocess.DEVNULL, capture_output=True, timeout=_ASK_SECONDS, cwd=pathlib.Path.home()
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return b"candide: yes" in said.stdout


def esp_gdb(compiler: str, path: str) -> str | None:
    """Espressif's own, by the name of the chip's compiler."""
    return shutil.which(pathlib.PurePath(compiler).name.replace("-gcc", "-gdb"), path=path)


def adapter(gdb: str) -> Debugger:
    return Debugger("gdb", [gdb, *(part for setting in _SETTINGS for part in ("-iex", setting)), "--interpreter=dap"], {}, helper="gdb")


def launch(program: pathlib.Path, serve: list[str]) -> dict:
    return {"request": "attach", "program": str(program), "target": f"| {_command_line(serve)}"}


def _command_line(argv: list[str]) -> str:
    """As gdb reads it: it hands it to a shell, and on Windows cuts it up itself, where a backslash is no part of a path."""
    return subprocess.list2cmdline([part.replace("\\", "/") for part in argv]) if os.name == "nt" else shlex.join(argv)


def serve_argv(openocd: str, board: Board) -> list[str]:
    """It speaks to the gdb that starts it, by a pipe: a port would let any program of this computer in."""
    return openocd_argv(openocd, board.debug, [*probe_speed(board), "init", "reset halt", _STOP_AT_A_FAULT, _LEAVE], gdb="pipe")
