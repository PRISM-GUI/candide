"""The door of a project that works in the background: other processes of the same user, a manager's
window first, ask it things and follow its agents. JSON on a local socket or named pipe (never pickles),
behind a key only the user can read (core/registry.py)."""

from __future__ import annotations

import concurrent.futures
import contextlib
import dataclasses
import functools
import itertools
import json
import logging
import multiprocessing.connection as connection
import os
import queue
import secrets
import socket
import threading
import time
from collections.abc import Callable, Collection, Mapping

import pydantic

from candide.agents import events
from candide.agents.sessions import Sessions
from candide.core.registry import Entry

_LOGGER = logging.getLogger(__name__)
_LARGEST = 16 * 1024 * 1024
_BEHIND = 10_000  # events a client may leave unread, besides the past it asked for
_CLOSING_SECONDS = 1.0
_REFUSED_SECONDS = 0.1  # before the next try: one refused still waits there


class DoorError(RuntimeError):
    """What the project answered instead of doing it, or why it cannot be reached."""


class Silent(DoorError):
    """It is there, but stuck or busy."""


class Gone(DoorError):
    """It ended before it answered."""

    def __init__(self) -> None:
        super().__init__("the project is gone")


def event_data(event: object) -> dict:
    return {field.name: _plain(getattr(event, field.name)) for field in dataclasses.fields(event)}


def event_of(kind: str, data: dict) -> object | None:
    """What `event_data` told; None for one this Candide does not know, from another version."""
    adapter = _adapter(kind)
    try:
        return adapter.validate_python(data) if adapter is not None else None
    except pydantic.ValidationError:
        return None


@functools.cache
def _adapter(kind: str) -> pydantic.TypeAdapter | None:
    made = getattr(events, kind, None)
    ours = dataclasses.is_dataclass(made) and made.__module__ == events.__name__
    return pydantic.TypeAdapter(made) if ours else None


def _plain(value: object) -> object:
    """Only what JSON has: dataclasses as objects, tuples as lists, anything else as its text."""
    if dataclasses.is_dataclass(value):
        return event_data(value)
    if isinstance(value, dict):
        return {str(key): _plain(each) for key, each in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(each) for each in value]
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


class Door:
    def __init__(self, calls: Mapping[str, Callable], sessions: Sessions, slow: Collection[str] = ("start", "send", "changes", "whole_diff")):
        """`calls`: what a client may ask, by name; each runs on that client's thread, a `slow` one on its
        own, so that the client's other calls go on. `follow` is added."""
        self._calls, self._sessions, self._slow = calls, sessions, slow
        self._key = secrets.token_bytes(32)
        self._closed = False
        self._clients: set[_Guest] = set()
        self._lock = threading.Lock()
        self._listener = connection.Listener(family="AF_PIPE" if os.name == "nt" else "AF_UNIX")
        self.address: str = self._listener.address
        threading.Thread(target=self._welcome, name="candide-door", daemon=True).start()

    @property
    def key(self) -> str:
        return self._key.hex()

    def close(self) -> None:
        """What was answered already still leaves."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            guests = list(self._clients)
        for guest in guests:
            guest.leave()
        with contextlib.suppress(OSError, EOFError):
            connection.Client(self.address).close()  # wakes the thread that waits for one
        self._listener.close()

    def _welcome(self) -> None:
        while not self._closed:
            try:
                conn = self._listener.accept()
            except (OSError, EOFError):  # one that left before it was welcome, or no file descriptor left for it
                time.sleep(_REFUSED_SECONDS)
                continue
            if self._closed:
                conn.close()
                return
            threading.Thread(target=self._serve, args=(conn,), name="candide-door-client", daemon=True).start()

    def _serve(self, conn: connection.Connection) -> None:
        """One client, until it leaves. The key is asked here: one that says nothing holds nobody else."""
        guest = _Guest(conn)
        with self._lock:
            if self._closed:
                conn.close()
                return
            self._clients.add(guest)
        try:
            connection.deliver_challenge(conn, self._key)
            connection.answer_challenge(conn, self._key)
            guest.start()
            while True:
                message = conn.recv_bytes(_LARGEST)
                with guest.answering:
                    self._answer(guest, message)
        except (OSError, EOFError, connection.AuthenticationError):
            pass
        except (ValueError, TypeError, KeyError, RecursionError) as error:
            _LOGGER.warning("a client of the door made no sense: %s", type(error).__name__)
        finally:
            guest.leave()
            with self._lock:
                self._clients.discard(guest)

    def _answer(self, guest: _Guest, message: bytes) -> None:
        asked = json.loads(message)
        number, name, args = asked["id"], asked["call"], dict(asked["args"])
        if name in self._slow:
            threading.Thread(target=self._call, args=(guest, number, name, args), name=f"candide-door-{name}", daemon=True).start()
        else:
            self._call(guest, number, name, args)

    def _call(self, guest: _Guest, number: object, name: str, args: dict) -> None:
        try:
            if name == "follow":
                result = guest.follow(self._sessions)
            elif name in self._calls:
                result = self._calls[name](**args)
            else:
                raise DoorError(f"there is no {name!r}")
            answer = {"id": number, "result": _plain(result)}
        except Exception as error:
            _LOGGER.info("the door's %s failed", name, exc_info=True)
            answer = {"id": number, "error": str(error) or type(error).__name__}
        guest.tell(answer)


class _Guest:
    """What goes to one client, on a thread of its own: the project never waits for it."""

    def __init__(self, conn: connection.Connection):
        self._conn = conn
        self._out: queue.SimpleQueue[dict | None] = queue.SimpleQueue()
        self._writer = threading.Thread(target=self._write, name="candide-door-writer", daemon=True)
        self._unfollow: Callable[[], None] | None = None
        self._most = _BEHIND
        self._left = threading.Lock()  # taken for good by who ends it
        self.answering = threading.RLock()  # held during a call, whose answer should still go

    def start(self) -> None:
        self._writer.start()

    def tell(self, message: dict) -> None:
        self._out.put(message)

    def follow(self, sessions: Sessions) -> None:
        if self._unfollow is not None:
            raise DoorError("followed already")

        def past(id: int, event: object) -> None:
            self._most += 1
            self.tell(_told(id, event, True))

        self._unfollow = sessions.follow(self._happened, past)
        if self._left.locked():  # meanwhile
            self._unfollow()

    def _happened(self, id: int, event: object) -> None:
        if self._out.qsize() < self._most:
            self.tell(_told(id, event, False))
        else:  # it does not read any more
            threading.Thread(target=self.leave, daemon=True).start()

    def leave(self) -> None:
        if not self._left.acquire(blocking=False):
            return
        if self._unfollow is not None:
            self._unfollow()
        answered = self.answering.acquire(timeout=_CLOSING_SECONDS)
        self._out.put(None)
        if answered:
            self.answering.release()
        if self._writer.is_alive():
            self._writer.join(_CLOSING_SECONDS)
        _hang_up(self._conn)

    def _write(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            while (message := self._out.get()) is not None:
                self._conn.send_bytes(json.dumps(message).encode())


def _told(id: int, event: object, past: bool) -> dict:
    return {"session": id, "event": type(event).__name__, "data": event_data(event), "past": past}


def _hang_up(conn: connection.Connection) -> None:
    """Closing alone would not wake a thread that reads or writes there."""
    if os.name != "nt":
        with contextlib.suppress(OSError, ValueError), socket.socket(fileno=os.dup(conn.fileno())) as line:
            line.shutdown(socket.SHUT_RDWR)
    with contextlib.suppress(OSError):
        conn.close()


class Client:
    """A project's door, from another process. Raises DoorError when it cannot be reached."""

    def __init__(self, entry: Entry, seconds: float = 5.0):
        self._conn = _reach(entry, seconds)
        self._numbers = itertools.count(1)
        self._waiting: dict[int, concurrent.futures.Future] = {}
        self._gone = False
        self._lock = threading.Lock()
        self._on_event: Callable[[int, str, dict, bool], None] | None = None
        threading.Thread(target=self._read, name="candide-door-answers", daemon=True).start()

    def call(self, name: str, /, *, seconds: float = 30.0, **args) -> object:
        """The project's answer. Not from `on_event`, which would wait for itself."""
        future: concurrent.futures.Future = concurrent.futures.Future()
        number = next(self._numbers)
        with self._lock:
            if self._gone:
                raise Gone()
            self._waiting[number] = future
            try:
                self._conn.send_bytes(json.dumps({"id": number, "call": name, "args": args}).encode())
            except OSError as error:
                raise Gone() from error
        try:
            return future.result(seconds)
        except concurrent.futures.TimeoutError:
            raise Silent("the project does not answer") from None
        finally:
            with self._lock:
                self._waiting.pop(number, None)

    def follow(self, on_event: Callable[[int, str, dict, bool], None]) -> None:
        """`on_event(session, kind, data, past)`, on a thread of this client: all that was said, then what comes."""
        self._on_event = on_event
        self.call("follow")

    @property
    def gone(self) -> bool:
        return self._gone

    def close(self) -> None:
        with self._lock:
            self._gone = True  # at once: what its reader still has is not wanted
        _hang_up(self._conn)

    def _read(self) -> None:
        try:
            while True:
                self._got(json.loads(self._conn.recv_bytes()))
        except (OSError, EOFError, ValueError, TypeError):
            pass
        finally:
            with self._lock:
                self._gone = True
                waiting = list(self._waiting.values())
            for future in waiting:
                future.set_exception(Gone())

    def _got(self, message: dict) -> None:
        if "event" in message:
            try:
                self._on_event(message["session"], message["event"], message["data"], message["past"])
            except Exception:
                _LOGGER.exception("an event of a project failed")
            return
        with self._lock:
            future = self._waiting.pop(message["id"], None)
        if future is None:
            return
        if "error" in message:
            future.set_exception(DoorError(message["error"]))
        else:
            future.set_result(message["result"])


def _reach(entry: Entry, seconds: float) -> connection.Connection:
    """On a thread: a process that is stuck would hold the caller for ever."""
    reached: concurrent.futures.Future = concurrent.futures.Future()

    def connect() -> None:
        try:
            conn = connection.Client(entry.address, authkey=bytes.fromhex(entry.key))
        except Exception as error:
            if reached.set_running_or_notify_cancel():
                reached.set_exception(error)
            return
        if reached.set_running_or_notify_cancel():
            reached.set_result(conn)
        else:  # nobody waits any more
            conn.close()

    threading.Thread(target=connect, name="candide-door-knock", daemon=True).start()
    try:
        return reached.result(seconds)
    except concurrent.futures.TimeoutError:
        reached.cancel()
        raise Silent(f"{entry.folder.name} does not answer") from None
    except (OSError, EOFError, ValueError, connection.AuthenticationError) as error:
        raise DoorError(f"{entry.folder.name} cannot be reached") from error
