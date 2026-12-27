"""How long each thread of a program ran, and how long it waited, and for what: from Linux's `/proc`.
`perf` counts only the time a thread computes, never what it waits for."""

from __future__ import annotations

import contextlib
import math
import os
import pathlib
import re
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

_LEAST_PAUSE = 0.02  # seconds between two looks
_TIMES_THE_LOOK = 10  # a look takes a tenth of the time it watches, at most
_MOST_JOINING = 2.0  # seconds to wait for the last look
_MOST_LOOKING_AGAIN = 0.2  # seconds between two looks for the programs, at least
_MOST_THREADS = 256  # looked at each time
_MOST_SEEN = 20_000  # in all: a program can make one for each thing it is asked
_ENDED = {"Z", "X"}  # still listed, until the one that started it asks how it ended
_NANOSECONDS = 1e9
_PERFS_OWN = {"perf", "perf-exec"}  # perf itself, also before it becomes the program
# What a thread waits for, by what the kernel says of where it is: the first that holds, from the most particular.
_REASONS = (
    ("futex", "a lock or another thread"),
    ("nanosleep", "a pause it asked for"),
    (r"do_wait\b", "another program"),
    ("poll|select", "an event"),
    ("pipe|sock|unix|skb|tcp|inet|wait_woken", "data from another program or the network"),
    ("tty|n_tty", "the terminal"),
    ("folio|io_|blk|jbd2", "the disk"),
)


class Thread(NamedTuple):
    """One thread of a program, or all those of one name."""

    name: str
    count: int  # threads of that name
    ran: float  # seconds on a processor
    queued: float  # seconds ready to run, while every processor was taken
    waited: float  # seconds neither running nor ready to run
    mostly: str  # what it waited for most; "" when it did not wait


def reason(state: str, wchan: str) -> str:
    """What a thread in that state waits for, in plain words; "" when it runs."""
    if state == "R":
        return ""
    said = next((said for words, said in _REASONS if re.search(words, wchan)), "")
    if said:
        return said
    return "the disk" if state == "D" else "something else"


@dataclass
class _Seen:
    """A thread, from the first look at it to the last."""

    name: str
    first: float
    at_first: tuple[float, float]  # the seconds it ran and was ready to run, as the system counts them since it began
    was_there: bool  # before the first look of all: what it did until then is not told
    last: float = 0.0
    now: tuple[float, float] = (0.0, 0.0)
    reasons: Counter[str] = field(default_factory=Counter)

    @property
    def waited(self) -> float:
        """What it was neither running nor ready to run: the time it went by, less what it did, and never less than 0."""
        return max(0.0, self.last - self.first - (sum(self.now) - sum(self.at_first)))

    @property
    def ran(self) -> float:
        return self.now[0] - (self.at_first[0] if self.was_there else 0.0)

    @property
    def queued(self) -> float:
        return self.now[1] - (self.at_first[1] if self.was_there else 0.0)


class Watch:
    """Follows the threads of some processes as they run, and says how long each ran and waited, and for what."""

    def __init__(self, find: Callable[[], Iterable[int]], proc: pathlib.Path = pathlib.Path("/proc")) -> None:
        """`find`: the numbers of the processes to look at now, which may be none at first."""
        self._find = find
        self._proc = proc
        self._seen: dict[tuple[int, int], _Seen] = {}
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self._pids: list[int] = []
        self._found_at = -math.inf
        self._looked = False

    def start(self) -> None:
        self._thread = threading.Thread(target=self._until_stopped, name="the times of the threads", daemon=True)
        self._thread.start()

    def stop(self) -> tuple[Thread, ...]:
        """Ends the watching, and gives what it saw."""
        self._stopped.set()
        if self._thread is not None:
            self._thread.join(_MOST_JOINING)
        with self._lock:
            return self._result()

    def look(self, now: float) -> None:
        """One look at every thread of the processes there are at `now`: the tests call it."""
        for pid in self._found(now):
            for tid in _tasks(self._proc, pid)[:_MOST_THREADS]:  # simplify: of more, the first ones only
                with contextlib.suppress(OSError, ValueError, IndexError):
                    self._note(now, pid, tid)
        self._looked = True

    def _until_stopped(self) -> None:
        while not self._stopped.is_set():
            began = time.monotonic()
            self.look(began)
            self._stopped.wait(max(_LEAST_PAUSE, _TIMES_THE_LOOK * (time.monotonic() - began)))

    def _found(self, now: float) -> list[int]:
        """The processes to look at, looked for each time until there is one, then at most every 0.2 seconds."""
        if not self._pids or now - self._found_at >= _MOST_LOOKING_AGAIN:
            self._pids, self._found_at = list(self._find()), now
        return self._pids

    def _note(self, now: float, pid: int, tid: int) -> None:
        name, state, wchan, ran, queued = _read_thread(self._proc / str(pid) / "task" / str(tid))
        if state in _ENDED:
            return
        with self._lock:
            if (key := (pid, tid)) not in self._seen:
                if len(self._seen) >= _MOST_SEEN:
                    return
                self._seen[key] = _Seen(name, now, (ran, queued), was_there=not self._looked)
            seen = self._seen[key]
            seen.name, seen.last, seen.now = name, now, (ran, queued)
            if said := reason(state, wchan):
                seen.reasons[said] += 1

    def _result(self) -> tuple[Thread, ...]:
        names: dict[str, list[_Seen]] = {}
        for seen in self._seen.values():
            names.setdefault(seen.name, []).append(seen)
        threads = [_thread_of(name, seens) for name, seens in names.items()]
        return tuple(sorted(threads, key=lambda thread: -(thread.ran + thread.waited)))


def _thread_of(name: str, seens: list[_Seen]) -> Thread:
    """The times of all those of one name, added up."""
    reasons: Counter[str] = Counter()
    for seen in seens:
        reasons += seen.reasons
    waited = _added(seens, "waited")
    mostly = reasons.most_common(1)[0][0] if reasons and waited else ""
    return Thread(name, len(seens), _added(seens, "ran"), _added(seens, "queued"), waited, mostly)


def _added(seens: list[_Seen], of: str) -> float:
    return sum(getattr(seen, of) for seen in seens)


def _read_thread(folder: pathlib.Path) -> tuple[str, str, str, float, float]:
    """Its name, its state, what it waits for, and the seconds it ran and was ready to run."""
    name = _text(folder / "comm")
    ran, queued = (int(each) / _NANOSECONDS for each in _text(folder / "schedstat").split()[:2])
    return name, _after_comm(_text(folder / "stat"))[0], _text(folder / "wchan"), ran, queued


def _text(path: pathlib.Path) -> str:
    """What the kernel wrote there, without the newline it may end with; `wchan` has none."""
    return path.read_bytes().decode("utf-8", "replace").removesuffix("\n")


def _after_comm(stat: str) -> list[str]:
    """The words after the name of a thread or a program, which may hold anything, a `)` too."""
    return stat[stat.rindex(")") + 1 :].split()


def _tasks(proc: pathlib.Path, pid: int) -> list[int]:
    """The numbers of the threads it has now; none when it is gone."""
    return _numbers(proc / str(pid) / "task")


def _numbers(folder: pathlib.Path) -> list[int]:
    """The numbered folders of one of `/proc`: its programs, or the threads of one."""
    try:
        return [int(entry.name) for entry in folder.iterdir() if entry.name.isdecimal()]
    except OSError:
        return []


def children_of(data: pathlib.Path, proc: pathlib.Path = pathlib.Path("/proc")) -> list[int]:
    """The programs that descend from the one whose command line holds `data`, however far below it. Not perf's own."""
    parents = _parents(proc)
    holder = next((pid for pid in parents if _holds(proc / str(pid) / "cmdline", data)), None)
    if holder is None:
        return []
    return sorted(pid for pid in parents if _descends_from(pid, holder, parents) and not _is_perf(proc, pid))


def _is_perf(proc: pathlib.Path, pid: int) -> bool:
    """Perf runs a program from a program of its own, which waits for it: that is no thread of the program."""
    with contextlib.suppress(OSError):
        return _text(proc / str(pid) / "comm") in _PERFS_OWN
    return False


def _parents(proc: pathlib.Path) -> dict[int, int]:
    """Of each program there, the number of the one that started it."""
    found: dict[int, int] = {}
    for pid in _numbers(proc):
        with contextlib.suppress(OSError, ValueError, IndexError):
            found[pid] = int(_after_comm(_text(proc / str(pid) / "stat"))[1])
    return found


def _holds(cmdline: pathlib.Path, data: pathlib.Path) -> bool:
    """Whether a command line names `data`, which nobody else does."""
    try:
        return os.fsencode(data) in cmdline.read_bytes()
    except OSError:
        return False


def _descends_from(pid: int, root: int, parents: dict[int, int]) -> bool:
    """Whether `pid` was started by `root`, however far below it."""
    while (parent := parents.get(pid)) is not None and parent != pid:
        if parent == root:
            return True
        pid = parent
    return False
