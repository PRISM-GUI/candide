"""What the programs Candide started use of the machine: each with its children, over time."""

from __future__ import annotations

import collections
import pathlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

KEPT_SAMPLES = 1200  # an hour, at one every 3 seconds
KEPT_ENDED = 20
WORTH_KEEPING = 10.0  # seconds: git and the like come and go all the time
_INTERPRETERS = re.compile(r"([Pp]ython[\d.]*w?|node|bash|sh|zsh|ruby|perl)$")
_NAMELESS = {"index", "cli", "main", "__main__", "server"}  # the folder tells more
_FOLDERS = {"dist", "bin", "lib", "build", "src", "out"}


@dataclass(frozen=True)
class Reading:
    """One process now. `reaped`: the CPU seconds of its children that have ended, which the system adds
    up: the compilers of a build live too shortly to be seen."""

    pid: int
    parent: int
    started: float
    name: str
    cpu: float
    reaped: float
    memory: int
    disk: int = 0  # bytes read and written so far; with those of its ended children where the system adds them up


@dataclass(frozen=True)
class Machine:
    cores: int
    memory: int
    available: int


@dataclass
class Program:
    pid: int
    started: float
    name: str
    cpu: float = 0.0  # percent of one core, now
    memory: int = 0
    processes: int = 1
    busiest: str = ""  # its process with the most memory, when that is not itself
    peak_cpu: float = 0.0
    peak_memory: int = 0
    ended: float | None = None
    samples: collections.deque[tuple[float, float, int]] = field(  # (time, cpu, memory)
        default_factory=lambda: collections.deque(maxlen=KEPT_SAMPLES)
    )
    seconds: float = 0.0  # of CPU so far, itself and every child
    disk: int = 0  # bytes read and written so far; Candide's own stay unknown, its programs' are in what the system says

    def take(self, now: float, group: Sequence[Reading], reaped: bool) -> None:
        seconds = sum(r.cpu + (r.reaped if reaped else 0.0) for r in group)
        if self.samples and now > self.samples[-1][0]:
            self.cpu = max(0.0, 100 * (seconds - self.seconds) / (now - self.samples[-1][0]))
        self.seconds = seconds
        if reaped:
            self.disk = max(self.disk, sum(r.disk for r in group))  # less when a child left with its own
        self.memory, self.processes = sum(r.memory for r in group), len(group)
        most = max(group, key=lambda r: r.memory)
        self.busiest = "" if most.pid == self.pid else most.name
        self.peak_cpu, self.peak_memory = max(self.peak_cpu, self.cpu), max(self.peak_memory, self.memory)
        self.samples.append((now, self.cpu, self.memory))


class Usage:
    def __init__(self, root: int):
        self._root = root  # Candide's own process
        self._live: dict[tuple[int, float], Program] = {}
        self._ended: collections.deque[Program] = collections.deque(maxlen=KEPT_ENDED)

    def take(self, now: float, readings: Iterable[Reading]) -> None:
        """What runs at `now`; a program that is not there any more has ended."""
        there = set()
        for first, group in programs(self._root, readings):
            key = (first.pid, first.started)
            there.add(key)
            program = self._live.setdefault(key, Program(first.pid, first.started, first.name))
            program.name = first.name  # between its start and its exec, it is still Candide
            # Candide's own finished children are programs, counted already
            program.take(now, group, reaped=first.pid != self._root)
        for key in self._live.keys() - there:
            program = self._live.pop(key)
            program.ended = now
            if now - program.started >= WORTH_KEEPING:
                self._ended.appendleft(program)

    def programs(self) -> list[Program]:
        """Those running, the most memory first, then those that ended, the last first."""
        return [*sorted(self._live.values(), key=lambda p: -p.memory), *self._ended]

    def running(self) -> list[Program]:
        return list(self._live.values())


TOGETHER = "All together"


@dataclass
class Peak:
    first: float
    last: float
    cpu: float = 0.0
    memory: int = 0
    disk: int = 0


class Peaks:
    """The most each program used since the last `give()`; those of the same name count as one."""

    def __init__(self) -> None:
        self._by_name: dict[str, Peak] = {}
        self._disk: dict[tuple[int, float], int] = {}  # of each program when last seen

    def take(self, now: float, running: Iterable[Program]) -> None:
        named: dict[str, list[Program]] = collections.defaultdict(list)
        for program in running:
            if len(program.samples) > 1:  # one just started may still go by Candide's name
                named[program.name].append(program)
                named[TOGETHER].append(program)
        for name, group in named.items():
            peak = self._by_name.setdefault(name, Peak(now, now))
            peak.last = now
            peak.cpu = max(peak.cpu, sum(p.cpu for p in group))
            peak.memory = max(peak.memory, sum(p.memory for p in group))
            peak.disk += sum(p.disk - self._disk.get((p.pid, p.started), 0) for p in group)
        self._disk = {(p.pid, p.started): p.disk for p in named[TOGETHER]}

    def now(self) -> dict[str, Peak]:
        """Those that lasted, by name."""
        return {name: replace(peak) for name, peak in self._by_name.items() if peak.last - peak.first >= WORTH_KEEPING}

    def give(self) -> dict[str, Peak]:
        """The same, and begins again."""
        given, self._by_name = self.now(), {}
        return given


def programs(root: int, readings: Iterable[Reading]) -> list[tuple[Reading, list[Reading]]]:
    """`root` alone, then each of its children with everything below it."""
    readings = list(readings)
    children = collections.defaultdict(list)
    for reading in readings:
        children[reading.parent].append(reading)
    own = [(r, [r]) for r in readings if r.pid == root]
    return own + [(child, _below(child, children)) for child in children[root]]


def _below(first: Reading, children: dict[int, list[Reading]]) -> list[Reading]:
    found, i = [first], 0
    while i < len(found):
        found += children[found[i].pid]
        i += 1
    return found


def program_name(argv: Sequence[str], fallback: str) -> str:
    """What a person calls the program run by `argv`: `python -m pytest` is pytest."""
    if not argv or not argv[0]:
        return fallback
    name = _stem(argv[0]).lstrip("-")  # a login shell is "-zsh"
    rest = list(argv[1:])
    if _INTERPRETERS.match(name):
        if "-m" in rest[:4] and rest.index("-m") + 1 < len(rest):
            at = rest.index("-m") + 1
            name, rest = rest[at], rest[at + 1 :]
        elif rest and not rest[0].startswith("-"):
            name, rest = _script(rest[0]), rest[1:]
    if rest and re.fullmatch(r"[a-z][a-z-]{1,15}", rest[0]):  # meson test, git fetch
        name = f"{name} {rest[0]}"
    return name or fallback


def _stem(path: str) -> str:
    name = re.split(r"[/\\]", path)[-1]
    return re.sub(r"\.(exe|py|js|mjs|cjs|sh)$", "", name)


def _script(path: str) -> str:
    name = _stem(path)
    if name in _NAMELESS:
        folders = [part for part in pathlib.PurePath(path).parts[:-1] if part not in _FOLDERS]
        return folders[-1] if folders else name
    return name


@dataclass(frozen=True)
class Limits:
    memory_percent: int  # of the machine's, for one program
    cpu_minutes: int  # a core kept busy that long; 0: never told


@dataclass(frozen=True)
class Alert:
    pid: int
    title: str
    text: str


_LOW = 0.05  # of the machine's memory available: it is about to swap, or to kill something
_SAMPLES = 3  # in a row, for memory: a peak of an instant is no news


class Alerts:
    """Says once that a program uses too much, and again only after it went well below the limit."""

    def __init__(self) -> None:
        self._told: set[tuple[str, int, float]] = set()

    def check(self, usage: Usage, machine: Machine, limits: Limits) -> list[Alert]:
        running = usage.running()
        found = []
        for program in running:
            share = 100 * _held(program) / machine.memory
            if self._new("memory", program, share >= limits.memory_percent, share < 0.8 * limits.memory_percent):
                text = f"It uses {size(program.memory)}, {share:.0f}% of this machine's memory."
                found.append(Alert(program.pid, f"{program.name} uses a lot of memory", text))
            busy = _busy_minutes(program)
            over = limits.cpu_minutes > 0 and busy >= limits.cpu_minutes
            if self._new("cpu", program, over, program.cpu < 50):
                text = f"It has kept the processor busy for {busy:.0f} minutes ({program.cpu:.0f}% of a core now)."
                found.append(Alert(program.pid, f"{program.name} is still busy", text))
        if running:
            most = max(running, key=lambda p: p.memory)
            free = machine.available / machine.memory
            if self._new("low", None, free < _LOW, free > 2 * _LOW):
                text = f"{size(machine.available)} left. {most.name} uses the most here: {size(most.memory)}."
                found.append(Alert(most.pid, "The memory is nearly full", text))
        return found

    def _new(self, kind: str, program: Program | None, over: bool, well_below: bool) -> bool:
        key = (kind, program.pid, program.started) if program else (kind, 0, 0.0)
        if well_below:
            self._told.discard(key)
        if not over or key in self._told:
            return False
        self._told.add(key)
        return True


def _held(program: Program) -> int:
    """The memory it kept over the last samples."""
    last = list(program.samples)[-_SAMPLES:]
    return min(memory for _t, _cpu, memory in last) if len(last) == _SAMPLES else 0


def _busy_minutes(program: Program) -> float:
    """For how long it has kept a core busy, until now."""
    since = None
    for time, cpu, _memory in reversed(program.samples):
        if cpu < 90:
            break
        since = time
    return 0.0 if since is None else (program.samples[-1][0] - since) / 60


def size(memory: float) -> str:
    return f"{memory / 1e9:.1f} GB" if memory >= 1e9 else f"{memory / 1e6:.0f} MB"
