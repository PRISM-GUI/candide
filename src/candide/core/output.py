"""What tools print while they run (a build, the tests), for whoever shows it."""

import itertools
import logging
import pathlib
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
    tone: str = "normal"  # a finish line's tone, decided where the command's end is known
    channel: str = "build"  # which panel shows it: "build" or "run"
    cwd: pathlib.Path | None = None  # a start event: where the command runs


class Output:
    """Runs, each started, written to and finished; observers see the events in order.

    Any thread; an observer showing them posts to the UI thread."""

    def __init__(self) -> None:
        self._ids = itertools.count(1)
        self._observers: list[Callable[[OutputEvent], None]] = []
        self._channels: dict[int, str] = {}  # run -> channel, until it finishes

    @property
    def running(self) -> bool:
        return bool(self._channels)

    def start(self, title: str, channel: str = "build", cwd: pathlib.Path | None = None) -> int:
        run = next(self._ids)
        self._channels[run] = channel
        self._emit(OutputEvent(run, "start", title=title, channel=channel, cwd=cwd))
        return run

    def write(self, run: int, lines: list[str]) -> None:
        channel = self._channels.get(run, "build")
        self._emit(OutputEvent(run, "lines", lines=tuple(lines), channel=channel))

    def finish(self, run: int, summary: str, tone: str = "muted") -> None:
        channel = self._channels.pop(run, "build")
        self._emit(OutputEvent(run, "finish", summary=summary, tone=tone, channel=channel))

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
