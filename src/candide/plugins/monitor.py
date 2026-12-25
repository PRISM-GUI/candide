"""Watches what the programs Candide started use: builds, tests, runs, agents, language servers, terminals."""

import datetime
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import replace

import psutil

from candide.core.core import Core
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.peaks_aside import PeaksAside
from candide.core.shared_memory import SharedMemory
from candide.core.usage import Alert, Alerts, Limits, Machine, Peak, Peaks, Program, Reading, Usage, program_name

INTERVAL = 3.0
KEPT_EVERY = 1800.0  # seconds: the peaks of each half hour stay, with the other facts
ASIDE_EVERY = 60.0  # until then they are in a file: Candide may be killed
_GRACE_SECONDS = 3.0
_LOGGER = logging.getLogger(__name__)


class MonitorPlugin:
    """Reads the processes on its own thread; observers are told on it."""

    def __init__(self, core: Core, interval: float = INTERVAL):
        self._core = core
        self._interval = interval
        self._lock = threading.Lock()
        self._usage, self._alerts, self._peaks = Usage(os.getpid()), Alerts(), Peaks()
        self._kept_at = self._aside_at = time.time()
        self._aside, self._shared = PeaksAside(core.persist_dir), SharedMemory()
        self.machine = machine()
        self._observers: list[Callable[[list[Alert]], None]] = []
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._watch, name="candide-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if not self._stopped.is_set():
            self._stopped.set()
            self._thread.join(_GRACE_SECONDS)
            self.keep_peaks()

    def observe(self, callback: Callable[[list[Alert]], None]) -> Callable[[], None]:
        """Told after each reading, with what uses too much since the one before."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def programs(self) -> list[Program]:
        with self._lock:
            return self._usage.programs()

    def samples(self, pid: int | None) -> list[tuple[float, float, int]]:
        """(time, CPU in percent of a core, bytes) of the last program with this pid; None: Candide's
        own and all its programs' together."""
        with self._lock:
            if pid is not None:
                return next((list(p.samples) for p in self._usage.programs() if p.pid == pid), [])
            total: dict[float, tuple[float, int]] = {}
            for program in self._usage.programs():
                for at, cpu, memory in program.samples:
                    before = total.get(at, (0.0, 0))
                    total[at] = (before[0] + cpu, before[1] + memory)
            return [(at, *used) for at, used in sorted(total.items())]

    def end(self, pid: int) -> None:
        """Stops a program Candide started, with everything it started: asked first, then killed. Takes
        a few seconds."""
        with self._lock:
            program = next((p for p in self._usage.running() if p.pid == pid), None)
        if program is None or pid == os.getpid():
            raise ValueError(f"no program of this project has the pid {pid}")
        try:
            first = psutil.Process(pid)
            if abs(first.create_time() - program.started) > 1:
                return  # the pid is another program's by now
            group = [first, *first.children(recursive=True)]
        except psutil.NoSuchProcess:
            return
        for signal in ("terminate", "kill"):
            for process in group:
                try:
                    getattr(process, signal)()
                except psutil.Error:
                    pass  # gone, or not ours to stop
            _gone, group = psutil.wait_procs(group, timeout=_GRACE_SECONDS)

    def keep_peaks(self) -> None:
        """The most each program used since the last time joins the facts' history."""
        with self._lock:
            peaks, self._kept_at = self._peaks.give(), time.time()
        if peaks:
            self._record(peaks)
        self._aside.forget()

    def _record(self, peaks: dict[str, Peak], at: datetime.datetime | None = None) -> None:
        self._core.facts.record("monitor", [_peak_fact(name, peak) for name, peak in peaks.items()], at=at)

    def _take_the_last_ones(self) -> None:
        """Those of a Candide that was killed."""
        if (left := self._aside.take()) is not None:
            self._record(*left)
        self._aside.forget()

    def _put_aside(self) -> None:
        with self._lock:
            peaks, self._aside_at = self._peaks.now(), time.time()
        if peaks:
            self._aside.write(peaks)

    def programs_command(self) -> dict:
        """The CPU and memory of each program of this project, the most memory first. Builds, tests, runs, agents,
        language servers and terminals, each with its children: {machine {cores, memory_mb, available_mb}, programs [{pid, name, cpu_percent (100 is
        one core), memory_mb, peak_memory_mb, peak_cpu_percent, cpu_seconds, disk_mb, processes, busiest, ended}]}.
        The last ones that ended are there too: what a build used at most is its peak_memory_mb.
        disk_mb is what it read and wrote so far. Memory several processes share is split between them on Linux;
        elsewhere it counts in each."""
        return {
            "machine": {
                "cores": self.machine.cores,
                "memory_mb": _mb(self.machine.memory),
                "available_mb": _mb(self.machine.available),
            },
            "programs": [
                {
                    "pid": p.pid, "name": p.name, "cpu_percent": round(p.cpu), "memory_mb": _mb(p.memory),
                    "peak_memory_mb": _mb(p.peak_memory), "peak_cpu_percent": round(p.peak_cpu),
                    "cpu_seconds": round(p.seconds, 1), "disk_mb": _mb(p.disk), "processes": p.processes, "busiest": p.busiest,
                    "ended": p.ended is not None,
                }
                for p in self.programs()
            ],
        }

    def history_command(self, pid: int | None = None, points: int = 60) -> list[dict]:
        """A program's CPU and memory over the last hour. `pid` is one of monitor.programs; without it, all
        together: [{seconds_ago, cpu_percent, memory_mb}], the oldest first. A memory that only grows is a leak.
        The peaks of each half hour of the days before: facts.query on the view usage_history."""
        samples = self.samples(pid)
        if not samples:
            return []
        points = min(max(points, 2), 1200)
        step, now = max(1, -(-len(samples) // points)), samples[-1][0]
        kept = samples[::-1][::step][::-1]  # from the last one back, so it is always there
        return [
            {"seconds_ago": round(now - at), "cpu_percent": round(cpu), "memory_mb": _mb(memory)} for at, cpu, memory in kept
        ]

    def _watch(self) -> None:
        try:
            self._take_the_last_ones()
        except Exception:
            _LOGGER.exception("the last peaks were not kept")
        while not self._stopped.wait(self._interval):
            try:
                self.read()
                if time.time() - self._kept_at >= KEPT_EVERY:
                    self.keep_peaks()
                elif time.time() - self._aside_at >= ASIDE_EVERY:
                    self._put_aside()
            except Exception:
                _LOGGER.exception("reading the processes failed")

    def read(self) -> None:
        readings, now, self.machine = read_processes(), time.time(), machine()
        self._shared.look(now, ((each.pid, each.started, each.memory) for each in readings))
        readings = [replace(each, memory=self._shared.own(each.pid, each.started, each.memory)) for each in readings]
        settings = self._core.settings.current
        with self._lock:
            self._usage.take(now, readings)
            self._peaks.take(now, self._usage.running())
            alerts = self._alerts.check(
                self._usage, self.machine, Limits(settings.memory_alert_percent, settings.cpu_alert_minutes)
            )
        for observer in list(self._observers):
            observer(alerts)


def _peak_fact(name: str, peak) -> Fact:
    nowhere = Location("", Range(Position(0, 0), Position(0, 0)))
    data = {"cpu_percent": round(peak.cpu), "disk_mb": _mb(peak.disk)}
    return Fact("usage", nowhere, "monitor", None, name, _mb(peak.memory), data)


def _mb(memory: int) -> int:
    return round(memory / 1e6)


def machine() -> Machine:
    memory = psutil.virtual_memory()
    return Machine(psutil.cpu_count() or 1, memory.total, memory.available)


def read_processes() -> list[Reading]:
    """Candide and everything below it."""
    own = psutil.Process()
    return [r for r in map(_reading, [own, *own.children(recursive=True)]) if r is not None]


def _reading(process: psutil.Process) -> Reading | None:
    try:
        with process.oneshot():
            cpu = process.cpu_times()
            return Reading(
                process.pid, process.ppid(), process.create_time(), _name(process),
                cpu.user + cpu.system, cpu.children_user + cpu.children_system, process.memory_info().rss, _disk(process),
            )
    except psutil.Error:
        return None  # it has just ended


def _disk(process: psutil.Process) -> int:
    try:
        used = process.io_counters()
    except (AttributeError, NotImplementedError, psutil.AccessDenied):  # macOS does not tell
        return 0
    return used.read_bytes + used.write_bytes


def _name(process: psutil.Process) -> str:
    if process.pid == os.getpid():
        return "Candide"
    try:
        argv = process.cmdline()
    except (psutil.AccessDenied, psutil.ZombieProcess):
        argv = []
    return program_name(argv, process.name())


def activate(core: Core):
    shared = core.host.monitor if core.host is not None else None  # it reads this same process
    core.monitor = shared or MonitorPlugin(core)
    core.commands.command("monitor.programs")(core.monitor.programs_command)
    core.commands.command("monitor.history")(core.monitor.history_command)
    return None if shared else core.monitor.stop
