"""A notebook being run: its kernel, the cells that wait for it, and what they give, written in them.

Everything here happens on one thread, the window's: the kernel's words come to it by `post`."""

from __future__ import annotations

import concurrent.futures
import threading
from collections.abc import Callable
from typing import NamedTuple, Protocol

from candide.core.notebook import source_of
from candide.core.notebook_outputs import Results

_MOST_WAITING = 100
_WHY = 300
_LONGEST_PROMPT = 1000
_HIDDEN = "\u2022" * 8  # for a password, however long


class Runs(Protocol):
    def run(self, code: str, profile: str = "", debug: int = 0, file: str = "") -> None: ...
    def interrupt(self) -> None: ...
    def answer(self, text: str) -> None: ...
    def ask(self, number: int, expression: str) -> None: ...
    def complete(self, number: int, code: str, at: int) -> None: ...
    def stop(self) -> None: ...


Hear = Callable[[dict], None]


class Question(NamedTuple):
    """The cell that runs waits for a line of the user's: `input()`."""

    prompt: str
    hidden: bool  # a password


class _Ran(NamedTuple):
    cell: dict
    results: Results

    @property
    def shows(self) -> bool:
        """The cell did not run again since, nor were its results cleared."""
        return self.cell["outputs"] is self.results.outputs


class _Display(NamedTuple):
    """An output that has a name, by which the kernel draws it again."""

    cell: dict
    results: Results  # the cell's, when it gave it
    output: dict


class Session:
    """`start(hear)` starts a kernel, or raises OSError. `changed()` is called after each change. `file_of(cell)`: the script
    whose lines a cell has, "" for none."""

    def __init__(
        self, start: Callable[[Hear], Runs], post: Callable[[Callable[[], None]], None], changed: Callable[[], None], file_of: Callable[[dict], str] = lambda _cell: "",
    ):
        self._file_of = file_of
        self._start, self._post, self._changed = start, post, changed
        self._kernel: Runs | None = None
        self._turn = 0  # of the kernel: what an ended one still says is not heard
        self._results = Results()
        self._displays: dict[str, list[_Display]] = {}  # by name
        self._ran: dict[int, _Ran] = {}  # by its number in this kernel, as the helper counts them
        self._runs = 0
        self._asked: dict[int, concurrent.futures.Future[str]] = {}
        self._questions = 0
        self.question: Question | None = None
        self.ran = 0  # goes up when a cell has ended
        self.gave = 0  # goes up when a cell's results or number change
        self.ready = False
        self.running: dict | None = None
        self.waiting: list[dict] = []
        self._apart: tuple[dict, dict] | None = None  # the cell to profile or to debug, and what that needs
        self.undebugged = ""  # why the cell to debug did not run
        self.missing = ""  # the package the project's Python has not
        self.trouble = ""  # why there is no kernel any more
        self.not_found: tuple[str, ...] = ()  # the modules the last cell that ended failed without
        self.failed: dict | None = None  # the last cell that ended, when it failed: those that waited do not run

    @property
    def busy(self) -> bool:
        return self.running is not None or bool(self.waiting)

    @property
    def turn(self) -> int:
        """Another number for each kernel."""
        return self._turn

    @property
    def alive(self) -> bool:
        return self._kernel is not None

    def run(self, cells: list[dict]) -> None:
        there = {id(cell) for cell in (self.running, *self.waiting)}
        self.failed = None
        self.waiting += [cell for cell in cells if cell["cell_type"] == "code" and id(cell) not in there]
        if self._kernel is None and self.waiting:
            self._open()
        self._next()
        self._changed()

    def profile(self, cell: dict, out: str) -> None:
        """Runs `cell`, and `out` tells afterwards where its time went."""
        self._run_apart(cell, {"profile": out})

    def debug(self, cell: dict, port: int) -> None:
        """Runs `cell` for the debugger that waits there."""
        self.undebugged = ""
        self._run_apart(cell, {"debug": port})

    def _run_apart(self, cell: dict, how: dict) -> None:
        if not self.waits(cell):
            self._apart = (cell, how)
            self.run([cell])

    def open(self) -> None:
        """Starts the kernel, for a cell to come."""
        if self._kernel is None:
            self._open()
            self._changed()

    def waits(self, cell: dict) -> bool:
        """Whether it runs, or is going to."""
        return any(each is cell for each in (self.running, *self.waiting))

    def forget(self, cell: dict) -> None:
        self.waiting = [each for each in self.waiting if each is not cell]

    def interrupt(self) -> None:
        self.waiting = []
        if self._kernel is not None and self.running is not None:
            self._kernel.interrupt()
        self._changed()

    def answer(self, text: str) -> None:
        """What was asked and the answer stay in the results, as in a terminal."""
        question, self.question = self.question, None
        if question is None or self._kernel is None:
            return
        self._results.add({"output_type": "stream", "name": "stdout", "text": f"{question.prompt}{_HIDDEN if question.hidden else text}\n"})
        self._write_results()
        self._kernel.answer(text)
        self._changed()

    def ask(self, expression: str) -> concurrent.futures.Future[str]:
        """What a Python expression that gives a string gives, once no cell runs; nothing of it shows. RuntimeError with why there is none."""
        return self._question(lambda kernel, number: kernel.ask(number, expression))

    def complete(self, code: str, at: int) -> concurrent.futures.Future[str]:
        """What the kernel knows to go at the `at`th character of `code` (`kernel_completions.read`). RuntimeError while a cell runs."""
        return self._question(lambda kernel, number: kernel.complete(number, code, at))

    def _question(self, put: Callable[[Runs, int], None]) -> concurrent.futures.Future[str]:
        future: concurrent.futures.Future[str] = concurrent.futures.Future()
        if self._kernel is None:
            future.set_exception(RuntimeError("no kernel runs"))
            return future
        self._questions += 1
        self._asked[self._questions] = future
        put(self._kernel, self._questions)
        return future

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
        self._apart = None
        self.question, self._displays = None, {}
        asked, self._asked = self._asked, {}
        for future in asked.values():
            future.set_exception(RuntimeError(trouble or "the kernel has ended"))
        self.trouble = trouble

    def _open(self) -> None:
        self._turn += 1
        self._ran, self._runs = {}, 0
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
        self._forget_displays(cell)
        cell["outputs"], cell["execution_count"] = self._results.outputs, None
        self._runs += 1
        self._ran = {number: ran for number, ran in self._ran.items() if ran.shows} | {self._runs: _Ran(cell, self._results)}
        self.gave += 1
        apart, how = self._apart or (None, {})
        self._kernel.run(source_of(cell), file=self._file_of(cell), **(how if apart is cell else {}))
        if apart is cell:
            self._apart = None

    def _told(self, turn: int, messages: list[dict]) -> None:
        for message in _merged(messages):
            if turn != self._turn:
                break  # its last words may have been heard just now: they are told
            self._hear(message)
        self._changed()

    def _hear(self, message: dict) -> None:
        match message["say"]:
            case "ready":
                self.ready = True
                self._next()
            case "undebugged":
                self.undebugged = message["why"][:_WHY]
            case "count" if self.running is not None:
                self.running["execution_count"] = message["count"]
                self.gave += 1
            case "output" if self.running is not None:
                self._name_display(message.get("display"), self._results.add(message["output"]))
                self._write_results()
            case "late":
                self._came_late(message["run"], message["output"])
            case "update":
                self._draw_again(message["display"], message["output"])
            case "ask" if self.running is not None:
                self.question = Question(message["prompt"][:_LONGEST_PROMPT], message["password"])
            case "clear" if self.running is not None:
                self._results.clear(message["wait"])
                self._write_results()
            case "done":
                self._done()
            case "told" if (future := self._asked.pop(message["number"], None)) is not None:
                if isinstance(message.get("text"), str):
                    future.set_result(message["text"])
                else:
                    future.set_exception(RuntimeError(str(message.get("why"))[:_WHY]))
            case "missing":
                self._end(missing=message["package"])
            case "failed":
                self._end(f"The kernel does not start: {message['why'][:_WHY]}")
            case "died" | "ended":
                self._end(_ended(message.get("why", "")))

    def _write_results(self) -> None:
        self.running["outputs"] = self._results.outputs
        self.gave += 1

    def _came_late(self, number: int, output: dict) -> None:
        ran = self._ran.get(number)
        if ran is not None and ran.shows:
            ran.results.add(output)
            ran.cell["outputs"] = ran.results.outputs
            self.gave += 1

    def _name_display(self, name: object, output: dict | None) -> None:
        if isinstance(name, str) and output is not None:
            self._displays.setdefault(name, []).append(_Display(self.running, self._results, output))

    def _forget_displays(self, cell: dict) -> None:
        kept = {name: [each for each in shown if each.cell is not cell] for name, shown in self._displays.items()}
        self._displays = {name: shown for name, shown in kept.items() if shown}

    def _draw_again(self, name: str, output: dict) -> None:
        """Wherever it shows, in cells that have ended too; not where the results were cleared since."""
        there = [each for each in self._displays.get(name, ()) if each.cell["outputs"] is each.results.outputs]
        drawn = [each._replace(output=new) for each in there if (new := each.results.draw_again(each.output, output)) is not None]
        for each in drawn:
            each.cell["outputs"] = each.results.outputs
        if drawn:
            self._displays[name] = drawn
            self.gave += 1

    def _done(self) -> None:
        self.ran += 1
        self.failed = self.running if self._results.failed else None
        self.running = self.question = None
        self.not_found = self._results.modules_not_found
        if self._results.failed:
            self.waiting = []
        self._next()

    def _end(self, trouble: str = "", missing: str = "") -> None:
        self.stop()
        self.failed = None
        self.missing, self.trouble = missing, trouble


def _merged(messages: list[dict]) -> list[dict]:
    """What a cell prints comes in many small pieces: those in a row as one. Of a display drawn many times, the last."""
    merged: list[dict] = []
    for message in messages:
        name = _stream_of(message)
        if name is not None and merged and _stream_of(merged[-1]) == name:
            before, text = merged[-1]["output"], message["output"]["text"]
            merged[-1] = {**message, "output": {**before, "text": before["text"] + text}}
        elif message["say"] == "update" and merged and merged[-1]["say"] == "update" and merged[-1]["display"] == message["display"]:
            merged[-1] = message
        else:
            merged.append(message)
    return merged


def _stream_of(message: dict) -> tuple[int | None, str] | None:
    """The ended run it is late for, if it is, and the stream's name."""
    output = message["output"] if message["say"] in ("output", "late") else {}
    return (message.get("run"), str(output.get("name"))) if output.get("output_type") == "stream" and isinstance(output.get("text"), str) else None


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
