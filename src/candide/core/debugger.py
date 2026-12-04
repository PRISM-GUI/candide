"""What a debug session shows the rest of Candide: its state, and where its variables come from.

The session (in `candide.dap`) publishes here; the window observes. Any thread."""

import logging
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Literal, Protocol

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Frame:
    id: int
    name: str
    path: str  # relative to the workspace when inside it, else absolute; "" without a source
    line: int  # 0-based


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


@dataclass(frozen=True)
class DebugState:
    status: Literal["idle", "starting", "running", "paused", "ended"] = "idle"
    text: str = ""  # the status bar's line
    frames: tuple[Frame, ...] = ()
    stop: int = 0  # which stop the frames belong to: a message while paused keeps it


class VariableSource(Protocol):
    def scopes(self, frame_id: int) -> Future: ...

    def variables(self, ref: int) -> Future: ...


class Debugger:
    """The current debug session's state and variables."""

    def __init__(self) -> None:
        self.state = DebugState()
        self.source: VariableSource | None = None
        self._observers: list[Callable[[DebugState], None]] = []

    def publish(self, state: DebugState) -> None:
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

    def scopes(self, frame_id: int) -> Future:
        return self._ask(lambda source: source.scopes(frame_id))

    def variables(self, ref: int) -> Future:
        return self._ask(lambda source: source.variables(ref))

    def _ask(self, ask: Callable[[VariableSource], Future]) -> Future:
        source = self.source
        if source is None:
            failed: Future = Future()
            failed.set_exception(RuntimeError("no debug session"))
            return failed
        return ask(source)
