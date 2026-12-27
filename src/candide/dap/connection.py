"""The messages of the Debug Adapter Protocol, framed with a Content-Length header: requests answered through futures.

Events, requests and the end are reported on the reading thread: they must not block."""

import itertools
import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import BinaryIO

_LOGGER = logging.getLogger(__name__)


class DapError(Exception):
    """The adapter refused a request."""


class AdapterEnded(DapError):
    """The adapter went away before it answered."""


class Connection:
    def __init__(
        self, on_event: Callable[[str, dict], None], on_closed: Callable[[], None], on_request: Callable[[str, dict], dict] | None = None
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
        self._to: BinaryIO | None = None  # where the requests are written, once the adapter can be reached
        self._reachable = threading.Event()

    def open(self, streams: Callable[[], tuple[BinaryIO, BinaryIO]]) -> None:
        """`streams`: where the adapter answers, and where it is asked. It may wait for them."""
        threading.Thread(target=self._read, args=(streams,), daemon=True).start()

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

    def _send(self, message: dict) -> None:
        data = json.dumps(message).encode()
        try:
            self._reachable.wait()
            with self._writing:
                self._to.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
                self._to.flush()
        except (OSError, ValueError, AttributeError):
            pass  # the adapter is gone: the reader fails the pending requests

    def _read(self, streams) -> None:
        try:
            stream, self._to = streams()
            self._reachable.set()
            while (message := _read_message(stream)) is not None:
                self._dispatch_safely(message)
        except ConnectionError:  # delve ends without closing it
            _LOGGER.debug("the debug adapter left", exc_info=True)
        except (OSError, ValueError):
            _LOGGER.exception("debug adapter stream broke")
        self._reachable.set()
        self._fail_pending()
        self._on_closed()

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
