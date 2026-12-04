"""Running one Meson command: its output streamed in batches, cancelled by the next build."""

import pathlib
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.output import Output
from candide.core.runner import RunHandle, Runner

_FLUSH_SECONDS = 0.05
_FLUSH_LINES = 100


@dataclass(frozen=True)
class RunResult:
    command: str
    exit_code: int
    cancelled: bool
    seconds: float
    errors: int = 0
    warnings: int = 0
    failed_tests: tuple[str, ...] = ()

    def __str__(self) -> str:
        """One line for the status bar."""
        if self.cancelled:
            return "cancelled"
        if not self.command:
            return "no build folder"
        details = []
        if self.errors:
            details.append(f"{self.errors} error{'s' if self.errors > 1 else ''}")
        if self.warnings:
            details.append(f"{self.warnings} warning{'s' if self.warnings > 1 else ''}")
        if self.failed_tests:
            details.append("tests " + ", ".join(self.failed_tests))
        verdict = "done" if self.exit_code == 0 else "failed"
        return f"{verdict}{': ' + ', '.join(details) if details else ''} ({self.seconds:.1f} s)"


@dataclass(frozen=True)
class Finished:
    """A command's end, with all its lines, for the caller's parsers."""

    exit_code: int
    cancelled: bool
    seconds: float
    lines: tuple[str, ...]


class _Batcher:
    """Lines to the output hub a batch at a time: per line would flood the window."""

    def __init__(self, output: Output, run: int):
        self._output = output
        self._run = run
        self._lock = threading.Lock()
        self._pending: list[str] = []
        self.all: list[str] = []
        self._done = threading.Event()
        self._ticker = threading.Thread(target=self._tick, daemon=True)
        self._ticker.start()

    def add(self, line: str) -> None:
        with self._lock:
            self._pending.append(line)
            self.all.append(line)
            full = len(self._pending) >= _FLUSH_LINES
        if full:
            self.flush()

    def flush(self) -> None:
        with self._lock:
            lines, self._pending = self._pending, []
        if lines:
            self._output.write(self._run, lines)

    def close(self) -> None:
        self._done.set()
        self._ticker.join()
        self.flush()

    def _tick(self) -> None:
        while not self._done.wait(_FLUSH_SECONDS):
            self.flush()  # a slow step's last lines show without waiting for the next


def _summary(finished: Finished) -> str:
    if finished.cancelled:
        return f"cancelled after {finished.seconds:.1f} s"
    verdict = "done" if finished.exit_code == 0 else f"failed (exit code {finished.exit_code})"
    return f"{verdict} in {finished.seconds:.1f} s"


class _Slot:
    """A folder's command from its start: its handle once the process exists. A cancel that
    comes before then is kept, and applied as soon as the handle is there."""

    def __init__(self, cancellable: bool):
        self.cancellable = cancellable
        self.handle: RunHandle | None = None
        self.cancel_requested = False


class Jobs:
    """At most one command per build folder. `setup` and `configure` hold the folder until
    done (a half-written folder is worse than a wait); a build or test cancels a running build
    or test of the same folder first."""

    def __init__(
        self,
        runner: Runner,
        output: Output,
        *,
        channel: str = "build",
        summarize: Callable[[Finished], str] = _summary,
        grace: float = 3.0,
    ):
        self._runner = runner
        self._output = output
        self._channel = channel  # the output's panel for these commands
        self._summarize = summarize  # the line a command's end leaves in the output
        self._grace = grace  # seconds a cancelled command has to stop before it is killed
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._running: dict[str, _Slot] = {}

    def run(
        self, folder: str, argv: list[str], cwd: pathlib.Path, *, cancellable: bool
    ) -> Finished:
        if cancellable:
            self._cancel_running(folder)
        with self._lock_of(folder):
            slot = _Slot(cancellable)  # before the start event: whoever sees it can cancel
            with self._guard:
                self._running[folder] = slot
            title = " ".join(argv)
            run = self._output.start(title, self._channel)
            batcher = _Batcher(self._output, run)
            start = time.monotonic()
            try:
                handle = self._runner.run(argv, cwd, batcher.add)
            except OSError as error:  # not installed, not executable: said in the output
                with self._guard:
                    self._running.pop(folder, None)
                batcher.add(f"cannot run {argv[0]}: {error.strerror or error}")
                batcher.close()
                finished = Finished(-1, False, time.monotonic() - start, tuple(batcher.all))
                self._output.finish(run, self._summarize(finished))
                return finished
            with self._guard:
                slot.handle = handle
                cancel_now = slot.cancel_requested
            if cancel_now:
                handle.cancel(self._grace)
            try:
                code = handle.wait()
            finally:
                with self._guard:
                    self._running.pop(folder, None)
                batcher.close()
            seconds = time.monotonic() - start
            finished = Finished(code, handle.cancelled, seconds, tuple(batcher.all))
            self._output.finish(run, self._summarize(finished))
            return finished

    def cancel_all(self) -> bool:
        """Cancels the running cancellable commands; True when there were any."""
        return self._cancel(None)

    def _cancel_running(self, folder: str) -> None:
        self._cancel([folder])

    def _cancel(self, folders: list[str] | None) -> bool:
        """Cancels the cancellable commands of `folders` (all when None); True when there were any."""
        handles = []
        with self._guard:
            names = list(self._running) if folders is None else folders
            slots = [self._running[name] for name in names if name in self._running]
            slots = [slot for slot in slots if slot.cancellable]
            for slot in slots:
                slot.cancel_requested = True
                if slot.handle is not None:
                    handles.append(slot.handle)
        for handle in handles:
            handle.cancel(self._grace)
        return bool(slots)

    def _lock_of(self, folder: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(folder, threading.Lock())
