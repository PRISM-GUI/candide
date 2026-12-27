"""What a debug session shows the rest of Candide: its state, where its variables come from, and
what the user asks of it (the frame to look at, the watches, whether values show in the code).

The session (in `candide.dap`) publishes here; the window observes. Any thread."""

import logging
import pathlib
import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Literal, Protocol

_LOGGER = logging.getLogger(__name__)


MOST_LISTED = 2000  # variables of a scope or of a value


@dataclass(frozen=True)
class Frame:
    id: int
    name: str
    path: str  # relative to the workspace when inside it, else absolute; "" without a source
    line: int  # 0-based
    thread: int | None = None  # the thread whose stack it is in
    instruction_pointer: str = ""  # where in machine code it is, as the debugger says ("0x401136"); "" when it says nothing


@dataclass(frozen=True)
class ThreadInfo:
    id: int
    name: str
    stopped: bool = True  # False: it runs on, with no stack to read


@dataclass(frozen=True)
class Scope:
    name: str
    ref: int


@dataclass(frozen=True)
class Variable:
    name: str
    value: str
    type: str
    ref: int  # 0: nothing to expand
    expression: str = ""  # what gives it in the whole frame, when the debugger says
    size: int = 0  # how many values it has by number or by key, when the debugger says


@dataclass(frozen=True)
class EvalResult:
    value: str
    type: str
    ref: int  # 0: nothing to expand
    size: int = 0  # as a Variable's


@dataclass(frozen=True)
class Memory:
    address: int
    size: int  # of the value there, 0 when it is not known
    about: str  # what is there: its type, or what leads there
    data: bytes


@dataclass(frozen=True)
class Instruction:
    address: int
    text: str
    symbol: str  # of the function it is in, as the debugger says it
    path: str  # relative to the workspace when inside it, as the debugger said it
    line: int | None  # of the code, as the debugger says it (1-based); None when it says nothing
    here: bool  # where the program is


@dataclass(frozen=True)
class DebugState:
    status: Literal["idle", "starting", "running", "paused", "ended"] = "idle"
    text: str = ""  # the status bar's line
    frames: tuple[Frame, ...] = ()
    stop: int = 0  # which stop the frames belong to: a message while paused keeps it
    threads: tuple[ThreadInfo, ...] = ()  # every thread of the program while paused
    thread: int | None = None  # the thread `frames` belong to: the one that stopped
    exception: str = ""  # "ValueError: boom" while paused on an exception
    changed: str = ""  # "total: 2 → 5" while paused because a value changed
    failed: bool = False  # ended with the program's non-zero exit code
    first: int = 0  # the frame to look at first: after an abort, the ones above are the C library's

    @property
    def shown(self) -> Frame | None:
        return self.frames[min(self.first, len(self.frames) - 1)] if self.frames else None


class VariableSource(Protocol):
    def scopes(self, frame_id: int) -> Future: ...

    def variables(self, ref: int) -> Future: ...

    def evaluate(self, expression: str, frame_id: int, context: str) -> Future: ...

    def frames(self, thread: int) -> Future: ...

    def write_value(self, expression: str, frame_id: int, path: pathlib.Path) -> str: ...

    @property
    def has_memory(self) -> bool:
        """Of a program in machine code: its bytes can be shown, and watched."""

    @property
    def has_instructions(self) -> bool:
        """Of a program in machine code: its instructions can be shown, round where it is."""

    @property
    def watched(self) -> tuple[str, ...]:
        """The values it stops for when they change."""

    def memory(self, expression: str, count: int, frame_id: int) -> Future: ...

    def stop_on_change(self, expression: str, on: bool, frame_id: int) -> Future: ...

    def set_value(self, expression: str, value: str, frame_id: int, holder: int = 0, name: str = "") -> Future: ...

    def waits(self, threads: tuple[ThreadInfo, ...], is_wanted: Callable[[], bool]) -> Future: ...


class Debugger:
    """The current debug session's state and variables."""

    def __init__(self) -> None:
        self.state = DebugState()
        self.source: VariableSource | None = None
        self.frame_id: int | None = None  # the frame the window shows; None: the top one
        self.thread_id: int | None = None  # the thread a step acts on; None: the one that stopped
        self.watches: list[str] = []
        self.inline_values = True
        self._observers: list[Callable[[DebugState], None]] = []
        self._watch_observers: list[Callable[[], None]] = []
        self._value_observers: list[Callable[[], None]] = []

    def publish(self, state: DebugState) -> None:
        if state.status != "paused" or state.stop != self.state.stop:
            self.frame_id = None
            self.thread_id = None
        self.state = state
        for callback in list(self._observers):
            try:
                callback(state)
            except Exception:
                _LOGGER.exception("debugger observer failed")

    def observe(self, callback: Callable[[DebugState], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def observe_watches(self, callback: Callable[[], None]) -> Callable[[], None]:
        return self._observed(self._watch_observers, callback)

    def observe_values(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Called when one was changed from here: what was read of the program before may not be true any more."""
        return self._observed(self._value_observers, callback)

    def _observed(self, observers: list[Callable[[], None]], callback: Callable[[], None]) -> Callable[[], None]:
        observers.append(callback)

        def unsubscribe() -> None:
            if callback in observers:
                observers.remove(callback)

        return unsubscribe

    def add_watch(self, expression: str) -> bool:
        if expression in self.watches:
            return False
        self.watches.append(expression)
        self._watches_changed()
        return True

    def remove_watch(self, expression: str) -> bool:
        if expression not in self.watches:
            return False
        self.watches.remove(expression)
        self._watches_changed()
        return True

    def toggle_inline_values(self) -> bool:
        """Flips whether values show in the code; the observers hear it as the same state again."""
        self.inline_values = not self.inline_values
        self.publish(self.state)
        return self.inline_values

    def _watches_changed(self) -> None:
        self._tell(self._watch_observers)

    def _tell(self, observers: list[Callable[[], None]]) -> None:
        for callback in list(observers):
            try:
                callback()
            except Exception:
                _LOGGER.exception("an observer of the debugger failed")

    def scopes(self, frame_id: int) -> Future:
        return self._ask(lambda source: source.scopes(frame_id))

    def evaluate(self, expression: str, frame_id: int | None = None, context: str = "repl") -> Future:
        """The expression in a frame (the shown one by default) as an EvalResult."""
        frame = frame_id if frame_id is not None else self._current_frame()
        if frame is None:
            failed: Future = Future()
            failed.set_exception(RuntimeError("not paused"))
            return failed
        return self._ask(lambda source: source.evaluate(expression, frame, context))

    def _current_frame(self) -> int | None:
        if self.frame_id is not None:
            return self.frame_id
        return self.state.shown.id if self.state.status == "paused" and self.state.shown else None

    def variables(self, ref: int) -> Future:
        return self._ask(lambda source: source.variables(ref))

    def frames(self, thread: int) -> Future:
        """The frames of a thread, as a tuple of Frame."""
        return self._ask(lambda source: source.frames(thread))

    def write_value(self, expression: str, path: pathlib.Path) -> str:
        """Writes a value of the shown frame as a CSV file; what is to be said of it. Waits for the program: not for the UI thread.
        Raises what says why it is no table."""
        source, frame = self.source, self._current_frame()
        if source is None or frame is None:
            raise RuntimeError("the program is not paused")
        return source.write_value(expression, frame, path)

    @property
    def has_memory(self) -> bool:
        return self.source is not None and self.source.has_memory

    @property
    def has_instructions(self) -> bool:
        return self.source is not None and self.source.has_instructions

    @property
    def stopping_on(self) -> tuple[str, ...]:
        """The values the program stops for when they change."""
        return self.source.watched if self.source is not None and self.state.status not in ("idle", "ended") else ()

    def waits(self) -> Future:
        """What each thread of the paused program waits for, as a tuple of Wait. Empty for a program that is not in machine code."""
        state = self.state
        if self.source is None or not self.source.has_memory or state.status != "paused" or len(state.threads) < 2:
            nothing: Future = Future()
            nothing.set_result(())
            return nothing
        return self._ask(lambda source: source.waits(state.threads, lambda: self.state.status == "paused" and self.state.stop == state.stop))

    def memory(self, expression: str, count: int = 0) -> Future:
        """The bytes of a value of the shown frame, or of what a pointer leads to, as Memory; `count`: 0 for enough of them."""
        return self._in_frame(lambda source, frame: source.memory(expression, count, frame))

    def stop_on_change(self, expression: str, on: bool = True) -> Future:
        """Stop when this value of the shown frame changes, until the program ends."""
        asked = self._in_frame(lambda source, frame: source.stop_on_change(expression, on, frame))
        asked.add_done_callback(lambda _done: self._watches_changed())
        return asked

    def set_value(self, expression: str, value: str, holder: int = 0, name: str = "") -> Future:
        """Change a value of the shown frame, as the language of the program writes it; what the debugger says it is now. `holder` and
        `name`: the container of the row and the name the debugger gave it there, when it is one of the program's variables."""
        asked = self._in_frame(lambda source, frame: source.set_value(expression, value, frame, holder, name))
        asked.add_done_callback(lambda done: None if done.cancelled() or done.exception() else self._tell(self._value_observers))
        return asked

    def _in_frame(self, ask: Callable[[VariableSource, int], Future]) -> Future:
        frame = self._current_frame()
        if frame is None:
            failed: Future = Future()
            failed.set_exception(RuntimeError("the program is not paused"))
            return failed
        return self._ask(lambda source: ask(source, frame))

    def _ask(self, ask: Callable[[VariableSource], Future]) -> Future:
        source = self.source
        if source is None:
            failed: Future = Future()
            failed.set_exception(RuntimeError("no debug session"))
            return failed
        return ask(source)


def when_all_done(futures: list[Future], then: Callable[[], None]) -> None:
    remaining = [len(futures)]
    lock = threading.Lock()

    def one_done(_done: Future) -> None:
        with lock:
            remaining[0] -= 1
            last = remaining[0] == 0
        if last:
            then()

    if not futures:
        then()
    for future in futures:
        future.add_done_callback(one_done)
