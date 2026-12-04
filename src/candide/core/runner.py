"""Runs a tool's commands and reads its files: here, on this machine.

The one seam between Candide and where a build happens. A remote runner (a machine reached
over ssh) or an agent's own worktree replaces `LocalRunner` without touching its callers.
"""

import os
import pathlib
import signal
import subprocess
import threading
from collections.abc import Callable
from typing import Protocol

_GRACE_SECONDS = 3.0


class RunHandle(Protocol):
    cancelled: bool

    def wait(self, timeout: float | None = None) -> int: ...

    def cancel(self, grace: float = _GRACE_SECONDS) -> None: ...


class Runner(Protocol):
    def run(
        self, argv: list[str], cwd: pathlib.Path, on_line: Callable[[str], None]
    ) -> RunHandle: ...

    def read_text(self, path: pathlib.Path) -> str | None: ...


class _LocalHandle:
    def __init__(self, process: subprocess.Popen, on_line: Callable[[str], None]):
        self._process = process
        self.cancelled = False
        self._reader = threading.Thread(
            target=_read_lines, args=(process.stdout, on_line), daemon=True
        )
        self._reader.start()

    def wait(self, timeout: float | None = None) -> int:
        code = self._process.wait(timeout)
        self._reader.join(timeout)  # every line delivered before the result
        return -1 if self.cancelled else code

    def cancel(self, grace: float = _GRACE_SECONDS) -> None:
        if self._process.poll() is not None:
            return
        self.cancelled = True
        # The whole group: ninja's compilers must stop with it.
        _signal_group(self._process, signal.SIGTERM)
        try:
            self._process.wait(grace)  # a process that ignores SIGTERM is killed after this
        except subprocess.TimeoutExpired:
            _signal_group(self._process, signal.SIGKILL)


class LocalRunner:
    """Commands as subprocesses of Candide; stdout and stderr as one stream of lines."""

    def run(
        self, argv: list[str], cwd: pathlib.Path, on_line: Callable[[str], None]
    ) -> _LocalHandle:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            # simplify: a process group is POSIX; on Windows use a job object.
            start_new_session=True,  # a process group of its own, for cancel
        )
        return _LocalHandle(process, on_line)

    def read_text(self, path: pathlib.Path) -> str | None:
        try:
            return pathlib.Path(path).read_bytes().decode("utf-8", errors="replace")
        except OSError:
            return None


def _read_lines(stream, on_line: Callable[[str], None]) -> None:
    for raw in stream:
        on_line(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
    stream.close()


def _signal_group(process: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(process.pid, sig)
    except ProcessLookupError:
        pass  # already gone
