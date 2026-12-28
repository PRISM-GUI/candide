"""How long a program takes: run it again and again, then say how long it takes and whether that is faster than the time
before, kept in the project's own `.candide` folder so that the next change compares with it."""

from __future__ import annotations

import datetime
import pathlib
import subprocess
import threading
import time
from collections import deque
from dataclasses import asdict

from candide.core import timings
from candide.core.core import Core
from candide.core.run_options import name_of_target
from candide.plugins.git import Git
from candide.plugins.run import RUN_CHANNEL, Program, RunPlugin, target_made_of

COMMAND = "run.time"
KEPT = "run.timings"  # what the times kept of a program are read with
_FILE = "timings.kept"
_MOST_SECONDS = 600.0  # one run, then it is ended
_LEAST, _MOST = 5, 30  # runs, when the time it takes decides: fewer cannot tell a change from chance
_MOST_SECONDS_IN_ALL = 10.0
_ASKED_MOST = 1_000  # runs one may ask for
_MOST_LINES = 2_000  # of a run, for the benchmarks it prints
_LAST_LINES = 12  # of them, said when it ends badly


class Timing:
    def __init__(self, core: Core, run: RunPlugin):
        self._core, self._run = core, run
        self._one = threading.Lock()  # two programs timed at once would time each other
        core.commands.command(COMMAND, mutating=True)(self.time)
        core.commands.command(KEPT, mutating=False)(self.kept)

    def time(self, program: str, runs: int = 0) -> dict:
        """Build a program, run it again and again, and say how long it takes and whether that is faster than the time
        before: to know what a change is worth. `program`: a file's path, or `target:NAME`. `runs`: how many; 0 lets
        the time it takes decide (five at least, thirty at most, ten seconds in all). Gives `said`, a line for the
        program and one for each benchmark it prints, and `measure`, what was kept of it; run.timings reads the times
        before that this one compares with."""
        asked = _asked(runs)
        with self._one:
            started = self._program(program)
            if isinstance(started, str):
                return _nothing(started)
            return self._timed(program, started, asked)

    def kept(self, program: str) -> list[dict]:
        """The times kept of a program, the newest first, each with its commit and its benchmarks: what run.time says is
        faster or slower. `program`: a file's path, or `target:NAME`, as it was timed."""
        return [asdict(each) for each in reversed(self._measures()) if each.program == program]

    def _program(self, program: str) -> Program | str:
        if (target := name_of_target(program) or target_made_of(self._core, program)) is None:
            return self._run.program_of_file(program)
        started = self._run.ready(target)
        return started if isinstance(started, str) else self._run.as_wanted(program, started)

    def _timed(self, program: str, started: Program, asked: int | None) -> dict:
        commit = _commit(self._core)
        changed = _changed(self._core, commit)
        shown = self._core.output.start(f"Timing {program}", channel=RUN_CHANNEL, cwd=started.cwd)
        made = _nothing("")
        try:
            made = self._measured(program, started, asked, commit, changed, shown)
            return made
        finally:
            lines = made["said"].splitlines()
            self._core.output.write(shown, lines[1:])
            self._core.output.finish(shown, lines[0] if lines else "", tone="muted" if made["measure"] else "error")

    def _measured(self, program: str, started: Program, asked: int | None, commit: str, changed: bool, shown: int) -> dict:
        """What the runs told, once it is kept; or why nothing was timed."""
        if (failed := self._warm_up(started)) is not None:
            return _nothing(failed)
        ran = self._runs(started, asked, shown)
        if isinstance(ran, str):
            return _nothing(ran)
        parts = timings.gathered(*ran)
        measure = timings.Measure(program, _when(), commit, changed, parts)
        said = _said(measure, self._before(program))
        self._keep(measure)
        return {"said": said, "measure": asdict(measure)}

    def _warm_up(self, started: Program) -> str | None:
        """Its files get into memory, so the runs that count are not the first; or what went wrong."""
        try:
            code, _seconds, lines = self._once(started)
        except subprocess.TimeoutExpired:
            return _no_end()
        return _failed(code, lines)

    def _runs(self, started: Program, asked: int | None, shown: int) -> tuple[list[float], list[dict[str, float]]] | str:
        """The time of each run that counts, and the benchmarks it printed; or what ended it all."""
        walls: list[float] = []
        printed: list[dict[str, float]] = []
        while _another(walls, asked):
            try:
                code, seconds, lines = self._once(started)
            except subprocess.TimeoutExpired:
                return _no_end()
            if (failed := _failed(code, lines)) is not None:
                return failed
            walls.append(seconds)
            printed.append(timings.benchmarks_of(lines))
            self._core.output.write(shown, [f"run {len(walls)}: {timings.said_time(seconds)}"])
        return walls, printed

    def _once(self, started: Program) -> tuple[int | None, float, list[str]]:
        """How it ended, how long it took, and what it wrote; subprocess.TimeoutExpired once it was ended."""
        lines: deque[str] = deque(maxlen=_MOST_LINES)
        began = time.perf_counter()
        code = self._run.watched(started, lines.append, _MOST_SECONDS)
        return code, time.perf_counter() - began, list(lines)

    def _before(self, program: str) -> timings.Measure | None:
        """The last time kept of the same program."""
        return next((each for each in reversed(self._measures()) if each.program == program), None)

    def _measures(self) -> list[timings.Measure]:
        file = self._file()
        return [] if file is None else timings.read(file)

    def _keep(self, measure: timings.Measure) -> None:
        file = self._file()
        if file is not None:
            timings.keep(file, measure)

    def _file(self) -> pathlib.Path | None:
        """In the project's own `.candide`, where an agent may read; None when the project keeps nothing there."""
        return None if self._core.persist_dir is None else self._core.persist_dir / _FILE


def _asked(runs: int) -> int | None:
    """How many runs the user asked for; None lets the time it takes decide."""
    if runs == 0:
        return None
    if not _LEAST <= runs <= _ASKED_MOST:
        raise ValueError(f"a program is timed {_LEAST} to {_ASKED_MOST} times: {runs} is not")
    return runs


def _another(walls: list[float], asked: int | None) -> bool:
    """Whether it is run once more: as many as were asked for, else five at least, then until thirty runs or ten
    seconds in all."""
    if asked is not None:
        return len(walls) < asked
    return len(walls) < _LEAST or (len(walls) < _MOST and sum(walls) < _MOST_SECONDS_IN_ALL)


def _failed(code: int | None, lines: list[str]) -> str | None:
    """What ended it all, nothing being timed then; None once it ended well."""
    if code is None:
        return "Stopped"
    if code == 0:
        return None
    return "\n".join([f"It ended with code {code}: nothing was timed", *lines[-_LAST_LINES:]])


def _no_end() -> str:
    return f"It ran for {_MOST_SECONDS / 60:.0f} minutes without ending: it was stopped, and nothing was timed"


def _nothing(said: str) -> dict:
    return {"said": said, "measure": None}


def _said(now: timings.Measure, before: timings.Measure | None) -> str:
    """A line for the program and one for each benchmark, compared with the last time of the same program."""
    whole, *benchmarks = timings.compared(now, before)
    than = "" if before is None else f", beside {before.commit or before.when}{' with changes' if before.is_changed else ''}"
    return "\n".join([f"{_line(whole)}, {len(now.parts[0].seconds)} runs{than}", *(f"{each.name}  {_line(each)}" for each in benchmarks)])


def _line(change: timings.Change) -> str:
    """Its time, then how it compares with the time before."""
    amount = f"{timings.said_time(change.seconds)}{_spread(change.spread)}"
    said = timings.said_change(change)
    return f"{amount}: {said}" if said else amount


def _spread(seconds: float) -> str:
    """Nothing when the runs all took as long."""
    return f" \u00b1 {timings.said_time(seconds)}" if seconds else ""


def _when() -> str:
    """In local time, to the second."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _commit(core: Core) -> str:
    """The first eight letters of the commit checked out; "" outside a repository, or in a folder the user does not
    trust."""
    return core.commit()[:8]


def _changed(core: Core, commit: str) -> bool:
    """Whether the files differ from the commit checked out: then its name alone does not say what was timed."""
    if not commit:
        return False
    try:
        return any(each.kind != "untracked" for each in Git(core.workspace.root).status().files)
    except (OSError, RuntimeError):
        return False
