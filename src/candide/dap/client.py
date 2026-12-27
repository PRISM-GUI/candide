"""A debug adapter as a child process, asked over its stdio. One that speaks over the network only
(delve) is told a port of this machine, "{port}" in its command, and calls it."""

import contextlib
import logging
import os
import pathlib
import socket
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable

import psutil

from candide.core.process_group import OWN_GROUP, own_group, signal_group
from candide.dap.connection import Connection

_LOGGER = logging.getLogger(__name__)
_STDERR_LINES = 20
_PORT = "{port}"
CALL_SECONDS = 20.0  # an adapter has to call back
_CALL_LOOKS = 0.2


class DapClient(Connection):
    def __init__(
        self,
        argv: list[str],
        cwd: pathlib.Path,
        env: dict[str, str] | None,
        on_event: Callable[[str, dict], None],
        on_closed: Callable[[], None],
        on_request: Callable[[str, dict], dict] | None = None,
    ):
        super().__init__(on_event, on_closed, on_request)
        self._stderr: deque[str] = deque(maxlen=_STDERR_LINES)
        self._listener = socket.create_server(("127.0.0.1", 0)) if any(_PORT in word for word in argv) else None
        port = str(self._listener.getsockname()[1]) if self._listener else ""
        self.process = subprocess.Popen(
            [word.replace(_PORT, port) for word in argv],
            cwd=cwd,
            env=None if env is None else {**os.environ, **env},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **OWN_GROUP,
        )
        own_group(self.process)
        self._started: list[psutil.Process] = []
        self._stderr_reader = self._draining(self.process.stderr)
        self.open(self._streams)

    def stderr_tail(self) -> list[str]:
        """The last lines the adapter wrote to stderr, once it has closed it."""
        self._stderr_reader.join(2.0)
        return list(self._stderr)

    def wait_gone(self, seconds: float) -> None:
        """Lets an adapter that was asked to end do it by itself."""
        try:
            self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            pass

    def close(self, grace: float = 2.0) -> None:
        """Ends the adapter, and what it started: politely first, then for good."""
        self.note_started()
        signal_group(self.process, kill=False)
        try:
            self.process.wait(grace)
        except subprocess.TimeoutExpired:
            pass
        signal_group(self.process, kill=True)
        self.process.wait()
        _end(self._started, grace)

    def note_started(self) -> None:
        """What the adapter started, and what that started, to be asked while they are there: gdb gives the server of a board a
        session of its own, out of the group, and a shell may be what starts that one."""
        with contextlib.suppress(psutil.Error):
            self._started = psutil.Process(self.process.pid).children(recursive=True) or self._started

    def _streams(self):
        """Where the adapter answers, and where it is asked."""
        if self._listener is None:
            return self.process.stdout, self.process.stdin
        self._draining(self.process.stdout)  # what it prints is not what it answers
        with self._listener as listener:
            listener.settimeout(_CALL_LOOKS)
            until = time.monotonic() + CALL_SECONDS
            while self.process.poll() is None and time.monotonic() < until:
                try:
                    called, address = listener.accept()
                except TimeoutError:
                    continue
                if not _is_from(self.process.pid, address):
                    _LOGGER.warning("somebody else called in place of the debug adapter")
                    called.close()
                    continue
                with called:  # the files keep it open
                    called.settimeout(None)
                    return called.makefile("rb"), called.makefile("wb")
        raise OSError("the debug adapter did not call back")

    def _draining(self, printed) -> threading.Thread:
        reader = threading.Thread(target=self._drain, args=(printed,), daemon=True)
        reader.start()
        return reader

    def _drain(self, printed) -> None:
        for line in printed:
            if text := line.decode(errors="replace").rstrip():
                self._stderr.append(text)


def _end(processes: list[psutil.Process], grace: float) -> None:
    """Most end by themselves once nobody asks them anything; an emulator would run for ever."""
    _gone, left = psutil.wait_procs(processes, grace)
    for end in (psutil.Process.terminate, psutil.Process.kill):
        for process in left:
            with contextlib.suppress(psutil.Error):
                end(process)
        _gone, left = psutil.wait_procs(left, grace)


def _is_from(pid: int, address: tuple[str, int]) -> bool:
    """Whether that process, or one it started, has this end of a connection: any user of the machine can call a port, and
    an adapter may ask for programs to be started."""
    try:
        started = psutil.Process(pid)
        processes = [started, *started.children(recursive=True)]
        return any(tuple(each.laddr) == address for process in processes for each in process.net_connections("tcp4"))
    except psutil.Error:
        return False
