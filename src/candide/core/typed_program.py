"""A program that is written to while it runs. On a terminal of its own where the system has them: a program that writes to a pipe keeps
what it says for later, and its answer would not come."""

from __future__ import annotations

import contextlib
import os
import select
import subprocess
import threading
from collections.abc import Callable
from typing import Any

from candide.core.hearing import Hearing
from candide.core.serial_port import Lines

try:
    import termios
except ImportError:  # Windows
    termios = None

_BLOCK = 4096
_TAKES_SECONDS = 5.0
LONGEST_LINE = 1000  # bytes: a terminal drops what is longer


class TypedProgram:
    """Its two ends: what `streams` gives to the program, and ours."""

    def __init__(self) -> None:
        self._text = Lines()
        self.hearing = Hearing(lambda: self._text.unfinished)
        self._using = threading.Lock()
        self._ours: int | None = None
        self._theirs: int | None = None
        self._process: subprocess.Popen | None = None

    def streams(self) -> dict[str, Any]:
        """For subprocess.Popen."""
        if termios is None:
            return {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
        self._ours, self._theirs = os.openpty()
        modes = termios.tcgetattr(self._theirs)
        modes[1] &= ~termios.OPOST  # its lines as it writes them
        modes[3] &= ~termios.ECHO  # what we write is not its answer
        termios.tcsetattr(self._theirs, termios.TCSANOW, modes)
        return dict.fromkeys(("stdin", "stdout", "stderr"), self._theirs)

    def started(self, process: subprocess.Popen | None) -> None:
        """None when it did not start."""
        self._process = process
        if self._theirs is not None:
            os.close(self._theirs)
            self._theirs = None
        if process is None:
            self._close()

    def read(self, on_line: Callable[[str], None]) -> None:
        """To its end."""
        while data := self._some():
            lines = self._text.feed(data)
            self.hearing.came(lines)
            for line in lines:
                on_line(line)
        if rest := self._text.unfinished:
            on_line(rest)
        self._close()

    def _some(self) -> bytes:
        if self._ours is None:
            return self._process.stdout.read1(_BLOCK)
        try:
            return os.read(self._ours, _BLOCK)
        except OSError:  # Linux says so that the last program that had it is gone
            return b""

    def send(self, line: str) -> None:
        """OSError when it cannot be written."""
        data = line.encode() + b"\n"
        with self._using:
            if self._ours is not None:
                if not select.select([], [self._ours], [], _TAKES_SECONDS)[1]:
                    raise OSError("the program does not read what is written to it")
                os.write(self._ours, data)
            elif self._process is not None and self._process.stdin is not None and not self._process.stdin.closed:
                self._process.stdin.write(data)
                self._process.stdin.flush()
            else:
                raise OSError("the program has ended")

    def _close(self) -> None:
        with self._using, contextlib.suppress(OSError):
            if self._ours is not None:
                os.close(self._ours)
                self._ours = None
            elif self._process is not None and self._process.stdin is not None:
                self._process.stdin.close()
