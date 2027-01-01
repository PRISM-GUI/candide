"""What tools print while they run (a build, the tests), for whoever shows it."""

import collections
import contextlib
import dataclasses
import itertools
import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from candide.core.ansi import look_left_open
from candide.core.commands import CALLER

KEPT_RUNS = 20  # for an agent that reads one again
KEPT_LINES = 5_000  # of a run, for a window that opens later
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
    by_agent: bool = False  # a start event: an agent ran it, not the user


class _Kept:
    """A run as printed so far, without its oldest lines past KEPT_LINES."""

    def __init__(self, start: OutputEvent) -> None:
        self.start = start
        self.rest: collections.deque[OutputEvent] = collections.deque()
        self._lines = 0

    def add(self, event: OutputEvent) -> None:
        dropped: list[str] = []
        if len(event.lines) > KEPT_LINES:  # one write may hold more lines than a run keeps
            dropped, event = list(event.lines[:-KEPT_LINES]), dataclasses.replace(event, lines=event.lines[-KEPT_LINES:])
        self.rest.append(event)
        self._lines += len(event.lines)
        while self._lines - len(self.rest[0].lines) >= KEPT_LINES:
            self._lines -= len(self.rest[0].lines)
            dropped += self.rest.popleft().lines
        if look := look_left_open("".join(dropped)):  # the event kept first has lines, else it would be dropped too
            first = self.rest[0]
            self.rest[0] = dataclasses.replace(first, lines=(look + first.lines[0], *first.lines[1:]))


def _told(kept: _Kept | None) -> tuple[OutputEvent, list[str], str] | None:
    if kept is None:
        return None
    lines = [line for event in kept.rest for line in event.lines]
    return kept.start, lines, next((event.summary for event in kept.rest if event.kind == "finish"), "")


def _went_wrong(kept: _Kept | None) -> bool:
    return kept is not None and bool(kept.rest) and kept.rest[-1].kind == "finish" and kept.rest[-1].tone == "error"


class Output:
    """Runs, each started, written to and finished; observers see the events in order.

    Any thread; an observer showing them posts to the UI thread."""

    def __init__(self) -> None:
        self._lock = threading.RLock()  # an event is kept and told as one step
        self._kept: dict[str, _Kept] = {}  # channel -> its last run
        self._runs: dict[int, _Kept] = {}  # the last ones, of any channel
        self._ids = itertools.count(1)
        self._observers: list[Callable[[OutputEvent], None]] = []
        self._channels: dict[int, str] = {}  # run -> channel, until it finishes
        self._together: set[str] = set()  # the channels whose runs are now the steps of one command
        self._first_failed: dict[str, _Kept] = {}  # channel -> of its last runs together

    @property
    def running(self) -> bool:
        return bool(self._channels)

    def running_on(self, channel: str) -> list[int]:
        """The runs of `channel` not finished yet."""
        with self._lock:
            return [run for run, on in self._channels.items() if on == channel]

    def start(self, title: str, channel: str = "build", cwd: pathlib.Path | None = None) -> int:
        run = next(self._ids)
        with self._lock:
            self._channels[run] = channel
            self._emit(OutputEvent(run, "start", title=title, channel=channel, cwd=cwd, by_agent=CALLER.get() is not None))
        return run

    def write(self, run: int, lines: list[str]) -> None:
        with self._lock:
            self._emit(OutputEvent(run, "lines", lines=tuple(lines), channel=self._channels.get(run, "build")))

    def finish(self, run: int, summary: str, tone: str = "muted") -> None:
        with self._lock:
            self._emit(OutputEvent(run, "finish", summary=summary, tone=tone, channel=self._channels.pop(run, "build")))

    def last(self, channel: str) -> tuple[OutputEvent, list[str], str] | None:
        """The last run of `channel`: its start, what it printed, and its end ("" while it runs)."""
        with self._lock:
            return _told(self._kept.get(channel))

    def runs(self) -> list[tuple[OutputEvent, list[str], str]]:
        """The last runs, the oldest first, each as last() tells it."""
        with self._lock:
            return [told for kept in self._runs.values() if (told := _told(kept)) is not None]

    @contextlib.contextmanager
    def together(self, channel: str):
        """The runs of `channel` started meanwhile are one: the first that fails is not forgotten when the next ones go well."""
        with self._lock:
            self._first_failed.pop(channel, None)
            self._together.add(channel)
        try:
            yield
        finally:
            with self._lock:
                self._together.discard(channel)

    def shown(self, channel: str) -> tuple[OutputEvent, list[str], str] | None:
        """As last(); of runs together, the first that failed."""
        with self._lock:
            return _told(self._first_failed.get(channel)) or self.last(channel)

    def failed(self, channel: str) -> bool:
        """Whether its last run ended, and badly; or one of those together."""
        with self._lock:
            return channel in self._first_failed or _went_wrong(self._kept.get(channel))

    def observe(
        self, callback: Callable[[OutputEvent], None], past: Callable[[OutputEvent], None] | None = None
    ) -> Callable[[], None]:
        """`past` is first told each channel's last run, so far; what comes next goes to `callback`."""
        with self._lock:
            if past is not None:
                for kept in sorted(self._kept.values(), key=lambda kept: kept.start.run):
                    for event in (kept.start, *kept.rest):
                        past(event)
            self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _emit(self, event: OutputEvent) -> None:
        with self._lock:
            self._keep(event)
            for callback in list(self._observers):
                try:
                    callback(event)
                except Exception:
                    _LOGGER.exception("output observer failed")

    def _keep(self, event: OutputEvent) -> None:
        if event.kind == "start":
            self._kept[event.channel] = self._runs[event.run] = _Kept(event)
            for old in list(self._runs)[:-KEPT_RUNS]:
                del self._runs[old]
            if event.channel not in self._together:
                self._first_failed.pop(event.channel, None)
        elif (kept := self._runs.get(event.run)) is not None:
            kept.add(event)
            if kept is not self._kept.get(event.channel):
                return  # a newer one is the channel's last
            if event.channel in self._together and _went_wrong(kept):
                self._first_failed.setdefault(event.channel, kept)
