"""Runs a tool's commands and reads its files: here, on this machine.

The one seam between Candide and where a build happens. A remote runner (a machine reached
over ssh) or an agent's own worktree replaces `LocalRunner` without touching its callers.
"""

import os
import pathlib
import subprocess
import threading
from collections.abc import Callable
from typing import Protocol

from candide.core.process_group import OWN_GROUP, own_group, signal_group
from candide.core.typed_program import TypedProgram

_GRACE_SECONDS = 3.0
_LONGEST_LINE = 1 << 20  # bytes; what is longer goes on in the next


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
        typed: TypedProgram | None = None,
    ) -> RunHandle: ...

    def read_text(self, path: pathlib.Path) -> str | None: ...


class _LocalHandle:
    def __init__(self, process: subprocess.Popen, read: Callable[[], None]):
        """`read`: what it prints, to the end."""
        self._process = process
        self.cancelled = False
        self._reader = threading.Thread(target=read, daemon=True)
        self._reader.start()

    def wait(self, timeout: float | None = None) -> int:
        code = self._process.wait(timeout)
        self._reader.join(_GRACE_SECONDS if timeout is None else timeout)  # every line before the result
        if self._reader.is_alive():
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
        typed: TypedProgram | None = None,
    ) -> _LocalHandle:
        """`typed`: who writes to it while it runs; else it has nothing to read."""
        streams = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT} if typed is None else typed.streams()
        process = None
        try:
            process = subprocess.Popen(argv, cwd=cwd, env=None if env is None else {**os.environ, **env}, **streams, **OWN_GROUP)
        finally:
            if typed is not None:
                typed.started(process)
        own_group(process)
        return _LocalHandle(process, lambda: _read_lines(process.stdout, on_line) if typed is None else typed.read(on_line))

    def read_text(self, path: pathlib.Path) -> str | None:
        """Its lines end with `\\n`, also where a tool wrote `\\r\\n`, as they do on Windows."""
        try:
            return pathlib.Path(path).read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")
        except OSError:
            return None


def _read_lines(stream, on_line: Callable[[str], None]) -> None:
    for raw in iter(lambda: stream.readline(_LONGEST_LINE), b""):  # one without an end would fill the memory
        on_line(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
    stream.close()

