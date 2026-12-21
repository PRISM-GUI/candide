"""Runs a tool's commands and reads its files: here, on this machine.

The one seam between Candide and where a build happens. A remote runner (a machine reached
over ssh) or an agent's own worktree replaces `LocalRunner` without touching its callers.
"""

import asyncio
import os
import pathlib
import signal
import subprocess
import threading
from collections.abc import Callable
from typing import Protocol

_GRACE_SECONDS = 3.0
_WINDOWS = os.name == "nt"
# a group of its own, for cancel
OWN_GROUP = (
    {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if _WINDOWS else {"start_new_session": True}
)


class RunHandle(Protocol):
    cancelled: bool

    def wait(self, timeout: float | None = None) -> int: ...

    def cancel(self, grace: float = _GRACE_SECONDS) -> None: ...


class Runner(Protocol):
    def run(
        self,
        argv: list[str],
        cwd: pathlib.Path,
        on_line: Callable[[str], None],
        env: dict[str, str] | None = None,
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
        self._reader.join(_GRACE_SECONDS if timeout is None else timeout)  # every line before the result
        if self._reader.is_alive() and timeout is None:
            self._end_group()  # a child that outlives the program and holds the pipe open
        return -1 if self.cancelled else code

    def cancel(self, grace: float = _GRACE_SECONDS) -> None:
        if self._process.poll() is not None and not self._reader.is_alive():
            return
        self.cancelled = True
        # The whole group, also once the main process is gone: ninja's compilers, a server
        # the program started, must stop with it.
        signal_group(self._process, kill=False)
        self._reader.join(grace)  # the pipe closes when the last of the group is gone
        self._end_group()

    def _end_group(self) -> None:
        signal_group(self._process, kill=True)
        self._process.wait()
        self._reader.join()


class LocalRunner:
    """Commands as subprocesses of Candide; stdout and stderr as one stream of lines."""

    def run(
        self,
        argv: list[str],
        cwd: pathlib.Path,
        on_line: Callable[[str], None],
        env: dict[str, str] | None = None,
    ) -> _LocalHandle:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=None if env is None else {**os.environ, **env},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            **OWN_GROUP,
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


def signal_group(process: subprocess.Popen | asyncio.subprocess.Process, *, kill: bool) -> None:
    """Ends a process started with OWN_GROUP, and the children it started."""
    try:
        if _WINDOWS:
            # simplify: Windows reaches the main process only; its children need a job object.
            process.kill() if kill else process.terminate()
        else:
            os.killpg(process.pid, signal.SIGKILL if kill else signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass  # already gone
