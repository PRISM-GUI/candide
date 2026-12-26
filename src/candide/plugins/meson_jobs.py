"""Running one Meson command: its output streamed in batches, cancelled by the next build."""

import pathlib
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass

from candide.core.ansi import strip_ansi, with_colours
from candide.core.output import Output
from candide.core.runner import RunHandle, Runner

_FLUSH_SECONDS = 0.05
_FLUSH_LINES = 100
_NAMED = 3  # failed tests, in the sentence
NOT_INSTALLED = " is not installed: File > Set Up Tools says how to get it"


def _not_started(program: str, error: OSError) -> str:
    if isinstance(error, FileNotFoundError) and error.filename == program:
        return f"{pathlib.PurePath(program).name}{NOT_INSTALLED}"
    return f"cannot run {program}: {error.strerror or error}"


@dataclass(frozen=True)
class RunResult:
    command: str
    exit_code: int
    cancelled: bool
    seconds: float
    errors: int = 0
    warnings: int = 0
    failed_tests: tuple[str, ...] = ()
    coverage: str = ""  # "67 % of the lines run", or why it is not known
    note: str = ""  # what else there is to know of what was made
    not_found: tuple[str, ...] = ()  # the Python modules that the build, or some of the tests, failed without
    out_of_memory: bool = False  # a compiler was stopped for lack of it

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
            more = len(self.failed_tests) - _NAMED
            details.append(f"tests {', '.join(self.failed_tests[:_NAMED])}{f' and {more} more' if more > 0 else ''}")
        if self.out_of_memory:
            details.append("the memory ran out")
        if self.not_found:
            details.append(f"not installed: {', '.join(self.not_found)}")
        if self.coverage:
            details.append(self.coverage)
        if self.note:
            details.append(self.note)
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
            self.all.append(strip_ansi(line))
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


def _reading(read: Callable[[str], list[str]] | None, add: Callable[[str], None]) -> Callable[[str], None]:
    def add_read(line: str) -> None:
        for shown in read(line):
            add(shown)

    return add if read is None else add_read


def _summary(finished: Finished) -> str:
    if finished.cancelled:
        return f"cancelled after {finished.seconds:.1f} s"
    verdict = "done" if finished.exit_code == 0 else f"failed (exit code {finished.exit_code})"
    return f"{verdict} in {finished.seconds:.1f} s"


def _tone(finished: Finished) -> str:
    return "muted" if finished.cancelled or finished.exit_code == 0 else "error"


class _Slot:
    """A folder's command from its start: its handle once the process exists. A cancel that
    comes before then is kept, and applied as soon as the handle is there."""

    def __init__(self, cancellable: bool):
        self.cancellable = cancellable
        self.handle: RunHandle | None = None
        self.output_run: int | None = None  # where it prints, once it runs
        self.cancel_requested = False


class Jobs:
    """At most one command per build folder. `setup` and `configure` hold the folder until
    done (a half-written folder is worse than a wait); a build or test cancels a running build
    or test of the same folder first, and every one still waiting for the folder."""

    def __init__(
        self,
        runner: Runner,
        output: Output,
        *,
        channel: str = "build",
        summarize: Callable[[Finished], str] = _summary,
        grace: float = 3.0,
        environment: Callable[[], dict[str, str]] = dict,
    ):
        self._runner = runner
        self._output = output
        self._channel = channel  # the output's panel for these commands
        self._summarize = summarize  # the line a command's end leaves in the output
        self._grace = grace  # seconds a cancelled command has to stop before it is killed
        self._environment = environment  # what every command needs; asked by the thread that runs it
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._running: dict[str, list[_Slot]] = {}  # the folder's commands, waiting or running

    def run(
        self,
        folder: str,
        argv: list[str],
        cwd: pathlib.Path,
        *,
        cancellable: bool,
        env: dict[str, str] | None = None,
        channel: str | None = None,
        title: str = "",
        read: Callable[[str], list[str]] | None = None,
    ) -> Finished:
        """`title`: the command as it is shown. `read`: what to show of each line it prints. `env`: OWN_COLOURS among it for tests."""
        slot = _Slot(cancellable)  # before the lock: a newer command can cancel this one while it waits
        for handle in self._enter(folder, slot):
            handle.cancel(self._grace)
        try:
            with self._turn(folder, slot, title := title or " ".join(argv)):
                if slot.cancel_requested:
                    return Finished(-1, True, 0.0, ())  # replaced while it waited: never starts
                return self._run_here(slot, argv, cwd, env, channel or self._channel, title, read)
        finally:
            self._leave(folder, slot)

    @contextmanager
    def _turn(self, folder: str, slot: _Slot, title: str):
        lock = self._lock_of(folder)
        if not lock.acquire(blocking=False):
            self._say_next(folder, slot, title)
            lock.acquire()
        try:
            yield
        finally:
            lock.release()

    def _say_next(self, folder: str, slot: _Slot, title: str) -> None:
        """Under the command that is waited for, unless it is being stopped for this one."""
        with self._guard:
            before = [other.output_run for other in self._running.get(folder, ()) if other is not slot and not other.cancel_requested]
        for run in before:
            if run is not None:
                self._output.write(run, [f"Next, once this is done: {title}"])

    def _run_here(
        self, slot: _Slot, argv: list[str], cwd: pathlib.Path, env: dict[str, str] | None, channel: str, title: str, read
    ) -> Finished:
        run = slot.output_run = self._output.start(title, channel, cwd)
        batcher = _Batcher(self._output, run)
        start = time.monotonic()
        try:
            handle = self._runner.run(argv, cwd, _reading(read, batcher.add), env=with_colours({**self._environment(), **(env or {})}))
        except OSError as error:  # not installed, not executable: said in the output
            batcher.add(_not_started(argv[0], error))
            batcher.close()
            finished = Finished(-1, False, time.monotonic() - start, tuple(batcher.all))
            self._output.finish(run, self._summarize(finished), _tone(finished))
            return finished
        with self._guard:
            slot.handle = handle
            cancel_now = slot.cancel_requested
        if cancel_now:
            handle.cancel(self._grace)
        try:
            code = handle.wait()
        finally:
            batcher.close()
        seconds = time.monotonic() - start
        finished = Finished(code, handle.cancelled, seconds, tuple(batcher.all))
        self._output.finish(run, self._summarize(finished), _tone(finished))
        return finished

    def cancel_all(self) -> bool:
        """Cancels the running cancellable commands; True when there were any."""
        return self._cancel(None)

    def _enter(self, folder: str, slot: _Slot) -> list[RunHandle]:
        """Registers `slot`; a cancellable one flags the folder's older commands in the same
        step, so none slips in between. Returns the handles to cancel."""
        with self._guard:
            older = self._running.setdefault(folder, [])
            handles = self._flag(older) if slot.cancellable else []
            older.append(slot)
        return handles

    def _leave(self, folder: str, slot: _Slot) -> None:
        with self._guard:
            self._running[folder].remove(slot)
            if not self._running[folder]:
                del self._running[folder]

    def _cancel(self, folders: list[str] | None) -> bool:
        """Cancels the cancellable commands of `folders` (all when None); True when there were any."""
        with self._guard:
            names = list(self._running) if folders is None else folders
            slots = [slot for name in names for slot in self._running.get(name, [])]
            handles = self._flag(slots)
            flagged = any(slot.cancellable for slot in slots)
        for handle in handles:
            handle.cancel(self._grace)
        return flagged

    @staticmethod
    def _flag(slots: list[_Slot]) -> list[RunHandle]:
        """Marks the cancellable `slots` as cancelled (the guard is held); the handles of those started."""
        flagged = [slot for slot in slots if slot.cancellable]
        for slot in flagged:
            slot.cancel_requested = True
        return [slot.handle for slot in flagged if slot.handle is not None]

    def _lock_of(self, folder: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(folder, threading.Lock())
