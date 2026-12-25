"""A notebook being run: its kernel, the cells that wait for it, and what they give, written in them.

Everything here happens on one thread, the window's: the kernel's words come to it by `post`."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Protocol

from candide.core.notebook import source_of
from candide.core.notebook_outputs import Results

_MOST_WAITING = 100
_WHY = 300


class Runs(Protocol):
    def run(self, code: str) -> None: ...
    def interrupt(self) -> None: ...
    def stop(self) -> None: ...


Hear = Callable[[dict], None]


class Session:
    """`start(hear)` starts a kernel, or raises OSError. `changed()` is called after each change."""

    def __init__(self, start: Callable[[Hear], Runs], post: Callable[[Callable[[], None]], None], changed: Callable[[], None]):
        self._start, self._post, self._changed = start, post, changed
        self._kernel: Runs | None = None
        self._turn = 0  # of the kernel: what an ended one still says is not heard
        self._results = Results()
        self.gave = 0  # goes up when a cell's results or number change
        self.ready = False
        self.running: dict | None = None
        self.waiting: list[dict] = []
        self.missing = ""  # the package the project's Python has not
        self.trouble = ""  # why there is no kernel any more

    @property
    def busy(self) -> bool:
        return self.running is not None or bool(self.waiting)

    @property
    def alive(self) -> bool:
        return self._kernel is not None

    def run(self, cells: list[dict]) -> None:
        there = {id(cell) for cell in (self.running, *self.waiting)}
        self.waiting += [cell for cell in cells if cell["cell_type"] == "code" and id(cell) not in there]
        if self._kernel is None and self.waiting:
            self._open()
        self._next()
        self._changed()

    def forget(self, cell: dict) -> None:
        self.waiting = [each for each in self.waiting if each is not cell]

    def interrupt(self) -> None:
        self.waiting = []
        if self._kernel is not None and self.running is not None:
            self._kernel.interrupt()
        self._changed()

    def restart(self) -> None:
        self.stop()
        self._open()
        self._changed()

    def stop(self) -> None:
        self._turn += 1
        if self._kernel is not None:
            self._kernel.stop()
        self._leave()

    def _leave(self, trouble: str = "") -> None:
        self._kernel, self.ready, self.running, self.waiting = None, False, None, []
        self.trouble = trouble

    def _open(self) -> None:
        self._turn += 1
        turn = self._turn
        self.missing = self.trouble = ""
        box = _Mailbox(self._post, lambda messages: self._told(turn, messages))
        try:
            self._kernel = self._start(box.put)
        except OSError as error:
            self._leave(f"The kernel does not start: {error}")

    def _next(self) -> None:
        if self._kernel is None or not self.ready or self.running is not None or not self.waiting:
            return
        cell = self.running = self.waiting.pop(0)
        self._results = Results()
        cell["outputs"], cell["execution_count"] = [], None
        self.gave += 1
        self._kernel.run(source_of(cell))

    def _told(self, turn: int, messages: list[dict]) -> None:
        for message in _merged(messages):
            if turn != self._turn:
                return
            self._hear(message)
        self._changed()

    def _hear(self, message: dict) -> None:
        match message["say"]:
            case "ready":
                self.ready = True
                self._next()
            case "count" if self.running is not None:
                self.running["execution_count"] = message["count"]
                self.gave += 1
            case "output" if self.running is not None:
                self._results.add(message["output"])
                self._write_results()
            case "clear" if self.running is not None:
                self._results.clear(message["wait"])
                self._write_results()
            case "done":
                self._done()
            case "missing":
                self._end(missing=message["package"])
            case "failed":
                self._end(f"The kernel does not start: {message['why'][:_WHY]}")
            case "died" | "ended":
                self._end(_ended(message.get("why", "")))

    def _write_results(self) -> None:
        self.running["outputs"] = self._results.outputs
        self.gave += 1

    def _done(self) -> None:
        self.running = None
        if self._results.failed:
            self.waiting = []
        self._next()

    def _end(self, trouble: str = "", missing: str = "") -> None:
        self.stop()
        self.missing, self.trouble = missing, trouble


def _merged(messages: list[dict]) -> list[dict]:
    """What a cell prints comes in many small pieces: those in a row as one."""
    merged: list[dict] = []
    for message in messages:
        name = _stream_of(message)
        if name is not None and merged and _stream_of(merged[-1]) == name:
            before, text = merged[-1]["output"], message["output"]["text"]
            merged[-1] = {"say": "output", "output": {**before, "text": before["text"] + text}}
        else:
            merged.append(message)
    return merged


def _stream_of(message: dict) -> str | None:
    output = message["output"] if message["say"] == "output" else {}
    return str(output.get("name")) if output.get("output_type") == "stream" and isinstance(output.get("text"), str) else None


def _ended(why: str) -> str:
    return "The kernel has ended." if not why else f"The kernel has ended: {why.splitlines()[-1][:_WHY]}"


class _Mailbox:
    """Gives what came since the last time in one go: a cell that prints a lot does not flood the window. Who puts
    waits when it is full."""

    def __init__(self, post: Callable[[Callable[[], None]], None], give: Callable[[list[dict]], None]):
        self._post, self._give = post, give
        self._messages: list[dict] = []
        self._changed = threading.Condition()

    def put(self, message: dict) -> None:
        with self._changed:
            self._changed.wait_for(lambda: len(self._messages) < _MOST_WAITING)
            self._messages.append(message)
            first = len(self._messages) == 1
        if first:
            self._post(self._take)

    def _take(self) -> None:
        with self._changed:
            messages, self._messages = self._messages, []
            self._changed.notify_all()
        self._give(messages)
