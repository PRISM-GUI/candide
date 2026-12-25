"""Debugging a program on its board: OpenOCD writes it there and serves gdb, which the Debug panel drives as any debug adapter."""

from __future__ import annotations

import pathlib
import shutil
import socket
import subprocess
import threading
from collections.abc import Collection, Iterable

from candide.core.languages import Debugger
from candide.core.output import Output
from candide.core.programs import find
from candide.core.runner import Runner

READY = "Candide: the board waits"  # what OpenOCD prints once the program is written and the chip is held
_ARM_GDBS = ("arm-none-eabi-gdb", "arm-none-eabi-gdb-py3", "gdb-multiarch", "gdb")
_ARM_CHECK = 'python gdb.execute("set architecture armv7e-m"); import gdb.dap; print("candide: yes")'
_START_SECONDS = 120  # a large program takes a while to write
_LEAVE_SECONDS = 3.0
_ASK_SECONDS = 20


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
    return Debugger("gdb", [gdb, "--interpreter=dap"], {})


def launch(program: pathlib.Path, port: int) -> dict:
    return {"request": "attach", "program": str(program), "target": f"127.0.0.1:{port}"}


def free_port() -> int:
    # simplify: another program may take it before OpenOCD does, which then says so. Upgrade: gdb talking to OpenOCD through a pipe.
    with socket.socket() as asked:
        asked.bind(("127.0.0.1", 0))
        return asked.getsockname()[1]


def serve_argv(openocd: str, scripts: Iterable[str], port: int, steps: Iterable[str]) -> list[str]:
    """`steps`: OpenOCD's commands that leave the chip held with its program. When gdb goes, the program runs by itself and OpenOCD ends."""
    files = [part for script in scripts for part in ("-f", script)]
    leave = "foreach core [target names] {$core configure -event gdb-detach {reset run; shutdown}}"
    commands = [f"gdb_port {port}", "telnet_port disabled", "tcl_port disabled", *steps, leave, f"echo {{{READY}}}"]
    return [openocd, *files, *(part for command in commands for part in ("-c", command))]


class Server:
    """OpenOCD, from the writing of the program to the end of the session."""

    def __init__(self, runner: Runner, output: Output, argv: list[str], root: pathlib.Path, environment: dict[str, str]):
        self._output, self._run = output, output.start(" ".join(argv), "build", root)
        self.lines: list[str] = []
        self._ready, self._gone = threading.Event(), threading.Event()
        try:
            self._handle = runner.run(argv, root, self._said, env=environment)
        except OSError as error:
            self._said(f"cannot run {argv[0]}: {error.strerror or error}")
            self._handle = None
            self._finish(-1)
            return
        threading.Thread(target=self._follow, name="candide-openocd", daemon=True).start()

    def is_ready(self, seconds: float = _START_SECONDS) -> bool:
        """Waits for the program to be written; False when it was not, and OpenOCD is gone then."""
        self._ready.wait(seconds)
        if READY not in self.lines:
            self.end()
            return False
        return True

    def holds(self) -> bool:
        return not self._gone.is_set()

    def end(self) -> None:
        """gdb is gone: OpenOCD starts the program and ends by itself, or is stopped."""
        if not self._gone.wait(_LEAVE_SECONDS) and self._handle is not None:
            self._handle.cancel()
            self._gone.wait(_LEAVE_SECONDS)

    def end_later(self) -> None:
        """Without waiting."""
        threading.Thread(target=self.end, name="candide-openocd-end", daemon=True).start()

    def _said(self, line: str) -> None:
        self.lines.append(line)
        self._output.write(self._run, [line])
        if line == READY:
            self._ready.set()

    def _follow(self) -> None:
        self._finish(self._handle.wait())

    def _finish(self, code: int) -> None:
        failed = READY not in self.lines
        self._output.finish(self._run, f"failed (exit code {code})" if failed else "the board was left", "error" if failed else "muted")
        self._gone.set()
        self._ready.set()  # nothing to wait for any more
