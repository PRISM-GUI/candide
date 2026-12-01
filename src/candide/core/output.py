"""What tools print while they run (a build, the tests), for whoever shows it."""

import itertools
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class OutputEvent:
    run: int
    kind: Literal["start", "lines", "finish"]
    title: str = ""
    lines: tuple[str, ...] = ()
    summary: str = ""


class Output:
    """Runs, each started, written to and finished; observers see the events in order.

    Any thread; an observer showing them posts to the UI thread."""

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self._observers: list[Callable[[OutputEvent], None]] = []

    def start(self, title: str) -> int:
        run = next(self._ids)
        self._emit(OutputEvent(run, "start", title=title))
        return run

    def write(self, run: int, lines: list[str]) -> None:
        self._emit(OutputEvent(run, "lines", lines=tuple(lines)))

    def finish(self, run: int, summary: str) -> None:
        self._emit(OutputEvent(run, "finish", summary=summary))

    def observe(self, callback: Callable[[OutputEvent], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _emit(self, event: OutputEvent) -> None:
        for callback in list(self._observers):
            try:
                callback(event)
            except Exception:
                _LOGGER.exception("output observer failed")
