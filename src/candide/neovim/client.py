"""Neovim as a child process, spoken to in MessagePack RPC (https://neovim.io/doc/user/api.html#rpc).

Nothing here waits for it: what is sent goes through a queue, since a Neovim that is busy stops reading. What it says
is reported on the reading thread, its end with the last lines of its stderr."""

from __future__ import annotations

import itertools
import logging
import pathlib
import queue
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future

from candide.core.process_group import OWN_GROUP, own_group, signal_group
from candide.neovim import msgpack

_LOGGER = logging.getLogger(__name__)
_REQUEST, _RESPONSE, _NOTIFICATION = 0, 1, 2
_STDERR_LINES = 20
_END = b""


class NeovimError(Exception):
    """Neovim refused a call, or ended before it answered."""


class NeovimClient:
    def __init__(self, argv: list[str], cwd: pathlib.Path, on_notification: Callable[[str, list], None], on_closed: Callable[[list[str]], None]):
        self._on_notification = on_notification
        self._on_closed = on_closed
        self._numbers = itertools.count(1)
        self._pending: dict[int, Future] = {}
        self._lock = threading.Lock()
        self._gone = False
        self._to_send: queue.SimpleQueue[bytes] = queue.SimpleQueue()
        self._stderr: deque[str] = deque(maxlen=_STDERR_LINES)
        self.process = subprocess.Popen(
            argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **OWN_GROUP
        )
        own_group(self.process)
        self._stderr_reader = self._start(self._drain_stderr, "stderr")
        self._start(self._write, "write")
        self._start(self._read, "read")

    @staticmethod
    def _start(work: Callable[[], None], name: str) -> threading.Thread:
        thread = threading.Thread(target=work, name=f"candide-neovim-{name}", daemon=True)
        thread.start()
        return thread

    def request(self, method: str, *arguments) -> Future:
        """A future of the answer; a refusal is a NeovimError."""
        future: Future = Future()
        number = next(self._numbers)
        message = msgpack.pack([_REQUEST, number, method, arguments])
        with self._lock:
            if self._gone:
                future.set_exception(NeovimError("Neovim has ended"))
                return future
            self._pending[number] = future
        self._to_send.put(message)
        return future

    def notify(self, method: str, *arguments) -> None:
        self._to_send.put(msgpack.pack([_NOTIFICATION, method, arguments]))

    def _stderr_tail(self) -> list[str]:
        self._stderr_reader.join(2.0)
        return list(self._stderr)

    def close(self, grace: float = 1.0) -> None:
        """Ends it, and what it started: politely first, then for good."""
        self._to_send.put(_END)
        signal_group(self.process, kill=False)
        try:
            self.process.wait(grace)
        except subprocess.TimeoutExpired:
            pass
        signal_group(self.process, kill=True)
        self.process.wait()

    def _write(self) -> None:
        pipe = self.process.stdin
        try:
            while message := self._to_send.get():
                pipe.write(message)
                pipe.flush()
            pipe.close()
        except OSError:
            pass  # it has ended: the reader says so

    def _read(self) -> None:
        try:
            while True:
                self._dispatch_safely(msgpack.read(self.process.stdout))
        except EOFError:
            pass
        except (OSError, ValueError):
            _LOGGER.exception("Neovim's messages cannot be read")
            signal_group(self.process, kill=True)
        self._to_send.put(_END)
        self._fail_pending()
        self._on_closed(self._stderr_tail())

    def _drain_stderr(self) -> None:
        for line in self.process.stderr:
            if text := line.decode(errors="replace").rstrip():
                self._stderr.append(text)

    def _dispatch_safely(self, message) -> None:
        try:
            self._dispatch(message)
        except Exception:  # one message, or its handler, must not end the reading
            _LOGGER.exception("a message of Neovim was not dealt with")

    def _dispatch(self, message) -> None:
        match message:
            case [2, str(name), list(arguments)]:
                self._on_notification(name, arguments)
            case [1, int(number), error, result]:
                self._answer(number, error, result)
            case [0, int(number), str(name), _]:  # nothing here answers questions
                self._to_send.put(msgpack.pack([_RESPONSE, number, f"Candide has no {name}", None]))
            case _:
                raise ValueError("not an RPC message")

    def _answer(self, number: int, error, result) -> None:
        with self._lock:
            future = self._pending.pop(number, None)
        if future is None:
            return
        if error is None:
            future.set_result(result)
        else:
            future.set_exception(NeovimError(_words(error)))

    def _fail_pending(self) -> None:
        with self._lock:
            self._gone = True
            pending, self._pending = list(self._pending.values()), {}
        for future in pending:
            future.set_exception(NeovimError("Neovim has ended"))


def _words(error) -> str:
    """An error is [kind, text]."""
    return str(error[1]) if isinstance(error, list) and len(error) == 2 else str(error)
