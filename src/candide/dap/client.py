"""A Debug Adapter Protocol client: the adapter as a child process, messages framed with a
Content-Length header over its stdio, requests answered through futures.

Events and the adapter's end are reported on the reading thread: they must not block."""

import itertools
import json
import logging
import os
import pathlib
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future

from candide.core.process_group import OWN_GROUP, own_group, signal_group

_LOGGER = logging.getLogger(__name__)
_STDERR_LINES = 20


class DapError(Exception):
    """The adapter refused a request."""


class AdapterEnded(DapError):
    """The adapter went away before it answered."""


class DapClient:
    def __init__(
        self,
        argv: list[str],
        cwd: pathlib.Path,
        env: dict[str, str] | None,
        on_event: Callable[[str, dict], None],
        on_closed: Callable[[], None],
        on_request: Callable[[str, dict], dict] | None = None,
    ):
        """`on_request` answers what the adapter asks: the response's body, or raises why not."""
        self._on_event = on_event
        self._on_closed = on_closed
        self._on_request = on_request or _refuse
        self._numbers = itertools.count(1)
        self._pending: dict[int, Future] = {}
        self._lock = threading.Lock()
        self._writing = threading.Lock()
        self._gone = False
        self._stderr: deque[str] = deque(maxlen=_STDERR_LINES)
        self.process = subprocess.Popen(
            argv,
            cwd=cwd,
            env=None if env is None else {**os.environ, **env},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **OWN_GROUP,
        )
        own_group(self.process)
        threading.Thread(target=self._read, daemon=True).start()
        self._stderr_reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_reader.start()

    def stderr_tail(self) -> list[str]:
        """The last lines the adapter wrote to stderr, once it has closed it."""
        self._stderr_reader.join(2.0)
        return list(self._stderr)

    def request(self, command: str, arguments: dict | None = None) -> Future:
        """A future of the response's body; a refusal is a DapError."""
        future: Future = Future()
        number = next(self._numbers)
        with self._lock:
            if self._gone:
                future.set_exception(AdapterEnded("the debug adapter has ended"))
                return future
            self._pending[number] = future
        message = {"seq": number, "type": "request", "command": command}
        if arguments is not None:
            message["arguments"] = arguments
        self._send(message)
        return future

    def close(self, grace: float = 2.0) -> None:
        """Ends the adapter, and what it started: politely first, then for good."""
        signal_group(self.process, kill=False)
        try:
            self.process.wait(grace)
        except subprocess.TimeoutExpired:
            pass
        signal_group(self.process, kill=True)
        self.process.wait()

    def _send(self, message: dict) -> None:
        data = json.dumps(message).encode()
        try:
            with self._writing:
                self.process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
                self.process.stdin.flush()
        except OSError:
            pass  # the adapter is gone: the reader fails the pending requests

    def _read(self) -> None:
        stream = self.process.stdout
        try:
            while (message := _read_message(stream)) is not None:
                self._dispatch_safely(message)
        except (OSError, ValueError):
            _LOGGER.exception("debug adapter stream broke")
        self._fail_pending()
        self._on_closed()

    def _drain_stderr(self) -> None:
        for line in self.process.stderr:
            if text := line.decode(errors="replace").rstrip():
                self._stderr.append(text)

    def _dispatch_safely(self, message: dict) -> None:
        try:
            self._dispatch(message)
        except Exception:  # a handler's failure must not end the reading
            _LOGGER.exception("debug adapter message handler failed")

    def _dispatch(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "response":
            self._answer(message)
        elif kind == "event":
            self._on_event(message.get("event", ""), message.get("body") or {})
        elif kind == "request":
            self._send(self._response(message))

    def _response(self, asked: dict) -> dict:
        about = {"seq": next(self._numbers), "type": "response", "request_seq": asked.get("seq"), "command": asked.get("command")}
        try:
            return {**about, "success": True, "body": self._on_request(str(asked.get("command")), asked.get("arguments") or {})}
        except Exception as error:
            return {**about, "success": False, "message": str(error)}

    def _answer(self, message: dict) -> None:
        with self._lock:
            future = self._pending.pop(message.get("request_seq"), None)
        if future is None:
            return
        if message.get("success"):
            future.set_result(message.get("body") or {})
        else:
            future.set_exception(DapError(_refusal(message)))

    def _fail_pending(self) -> None:
        with self._lock:
            self._gone = True
            pending, self._pending = list(self._pending.values()), {}
        for future in pending:
            future.set_exception(AdapterEnded("the debug adapter has ended"))


def _refuse(_command: str, _arguments: dict) -> dict:
    raise DapError("not supported")


def _refusal(response: dict) -> str:
    """Why the adapter refused: its message, else the formatted error some adapters (lldb-dap)
    put in the body instead."""
    error = (response.get("body") or {}).get("error") or {}
    return response.get("message") or error.get("format") or "request failed"


def _read_message(stream) -> dict | None:
    length = None
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        name, _, value = line.decode("ascii", errors="replace").partition(":")
        if name.lower() == "content-length":
            length = int(value)
    if length is None:
        raise ValueError("a message without Content-Length")
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body)
