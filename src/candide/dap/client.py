"""A Debug Adapter Protocol client: the adapter as a child process, messages framed with a
Content-Length header over its stdio, requests answered through futures. One that speaks over
the network only (delve) is told a port of this machine, "{port}" in its command, and calls it.

Events and the adapter's end are reported on the reading thread: they must not block."""

import itertools
import json
import logging
import os
import pathlib
import socket
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future

import psutil

from candide.core.process_group import OWN_GROUP, own_group, signal_group

_LOGGER = logging.getLogger(__name__)
_STDERR_LINES = 20
_PORT = "{port}"
_CALL_SECONDS = 20.0  # an adapter has to call back
_CALL_LOOKS = 0.2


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
        self._listener = socket.create_server(("127.0.0.1", 0)) if any(_PORT in word for word in argv) else None
        self._to = None  # where the requests are written, once the adapter can be reached
        self._reachable = threading.Event()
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
        threading.Thread(target=self._read, daemon=True).start()
        self._stderr_reader = threading.Thread(target=self._drain, args=(self.process.stderr,), daemon=True)
        self._stderr_reader.start()
        if self._listener is not None:  # what it prints is not what it answers
            threading.Thread(target=self._drain, args=(self.process.stdout,), daemon=True).start()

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

    def wait_gone(self, seconds: float) -> None:
        """Lets an adapter that was asked to end do it by itself."""
        try:
            self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            pass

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
            self._reachable.wait()
            with self._writing:
                self._to.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
                self._to.flush()
        except (OSError, ValueError, AttributeError):
            pass  # the adapter is gone: the reader fails the pending requests

    def _streams(self):
        """Where the adapter answers, and where it is asked."""
        if self._listener is None:
            return self.process.stdout, self.process.stdin
        with self._listener as listener:
            listener.settimeout(_CALL_LOOKS)
            until = time.monotonic() + _CALL_SECONDS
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

    def _read(self) -> None:
        try:
            stream, self._to = self._streams()
            self._reachable.set()
            while (message := _read_message(stream)) is not None:
                self._dispatch_safely(message)
        except (OSError, ValueError):
            _LOGGER.exception("debug adapter stream broke")
        self._reachable.set()
        self._fail_pending()
        self._on_closed()

    def _drain(self, printed) -> None:
        for line in printed:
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


def _is_from(pid: int, address: tuple[str, int]) -> bool:
    """Whether that process, or one it started, has this end of a connection: any user of the machine can call a port, and
    an adapter may ask for programs to be started."""
    try:
        started = psutil.Process(pid)
        processes = [started, *started.children(recursive=True)]
        return any(tuple(each.laddr) == address for process in processes for each in process.net_connections("tcp4"))
    except psutil.Error:
        return False
