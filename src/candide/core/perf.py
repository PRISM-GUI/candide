"""Linux's `perf`, which notes where a compiled program's time goes: how it is run, and what `perf script` prints,
as folded text (see profiles.py)."""

from __future__ import annotations

import functools
import itertools
import pathlib
import re
from collections import Counter
from collections.abc import Callable

from candide.core.profiles import MOST_BYTES

RATE = 999  # samples a second; not 1000, which would beat with what a program does every millisecond
_MOST_STACKS = 100_000
_DEEPEST = 300
_MOST_OURS = 12  # frames kept for the lines: what the standard library adds between two of ours is less
_WORTH_SAYING = 0.05
_LEVEL = pathlib.Path("/proc/sys/kernel/perf_event_paranoid")
_UNREAD = "[stack not read]"
_BEFORE = {"perf", "perf-exec"}  # perf itself, also before it becomes the program
_COUNTED = ("instructions", "cycles", "branches", "branch-misses", "cache-misses")
# `comm tid`, then a frame a line, the innermost first: `<tab> address function (file)`, then an empty line.
_SAMPLE = re.compile(r"(\S.*?)\s+\d+\s*")
_FRAME = re.compile(r"\s+[0-9a-f]+ (.*?)(?:\+0x([0-9a-f]+)\))?")  # the offset in its file: from perf 6.4 on
_FILE = re.compile(r" \((?=[/\[])")


type Places = tuple[tuple[str, int], ...]  # from the inside out: a file, an offset in it


def record_command(perf: str, data: pathlib.Path, counts: pathlib.Path, program: list[str]) -> list[str]:
    """The counting is inside the sampling: the other way round, the work of perf itself is counted too."""
    return [*_record(perf, data), "--", *_count(perf, counts), "--", *program]


def join_command(perf: str, data: pathlib.Path, counts: pathlib.Path, pid: int, seconds: int) -> list[str]:
    """Of a program that runs already."""
    return [*_record(perf, data), "-p", str(pid), "--", *_count(perf, counts), "-p", str(pid), "--", "sleep", str(seconds)]


def _count(perf: str, counts: pathlib.Path) -> list[str]:
    return [perf, "stat", "-x,", "-o", str(counts), "-e", ",".join(f"{name}:u" for name in _COUNTED)]


def _record(perf: str, data: pathlib.Path) -> list[str]:
    # -B: reading every library again at the end can take longer than Stop waits
    return [perf, "record", "-F", str(RATE), "--call-graph", "dwarf", "-B", "-o", str(data)]


def counted(text: str) -> str:
    """What `perf stat -x,` wrote, in words; "" where the processor's counters cannot be read, as in most virtual machines."""
    found: Counter[str] = Counter()
    for line in text.splitlines():
        amount, _, event, *_ = [*line.split(","), "", "", ""]
        # `cycles:u`, or `cpu_core/cycles/u` on a processor with two kinds of cores
        name = next((name for name in _COUNTED if name in re.split(r"[/:]", event)), None)
        if name is not None and amount.isascii() and amount.isdecimal():
            found[name] += int(amount)
    instructions = found["instructions"]
    said = []
    if instructions and found["cycles"]:
        said.append(f"{instructions / found['cycles']:.1f} instructions a cycle")
    if found["branches"] and "branch-misses" in found:
        said.append(f"{found['branch-misses'] / found['branches']:.1%} of the branches guessed wrong")
    if instructions and "cache-misses" in found:
        said.append(f"{found['cache-misses'] * 1000 / instructions:.2g} cache misses in 1,000 instructions")
    return " \u00b7 ".join(said)


def script_command(perf: str, data: pathlib.Path, offsets: bool = True) -> list[str]:
    """`offsets`: where each function's address is in its file, which a perf before 6.4 refuses to say.
    simplify: functions the compiler put inside others are not told apart (--no-inline): naming them takes perf
    minutes for a large program."""
    return [perf, "script", "-i", str(data), "--no-inline", "-F", f"comm,tid,ip,sym,dso{',dsoff' if offsets else ''}"]


class Reader:
    """Takes what `perf script` prints, a line at a time: there can be gigabytes of it."""

    def __init__(self, is_ours: Callable[[str], bool] = lambda _file: False) -> None:
        """`is_ours`: whether a program or a library was made from the project's code."""
        self.stacks: Counter[tuple[str, ...]] = Counter()
        self.hits: Counter[Places] = Counter()  # samples by where they were in what is ours
        self._is_ours = functools.cache(is_ours)
        self._ours: list[tuple[str, int]] = []
        self._unread = 0
        self._thread = ""
        self._frames: list[str] = []

    def line(self, line: str) -> None:
        if not line.strip():
            self._end()
        elif found := _FRAME.fullmatch(line):
            if self._thread and len(self._frames) < _DEEPEST:
                self._note_place(found)
                self._frames.append(_name(found[1]))
        elif found := _SAMPLE.fullmatch(line):
            self._end()
            self._thread = found[1]

    def folded(self) -> str:
        """A sample stands for the time to the next one, in microseconds. The longest first, and as many as are read back."""
        self._end()
        lines = [f"{';'.join(stack)} {count * 1_000_000 / RATE:.0f}\n" for stack, count in self.stacks.most_common()]
        sizes = itertools.accumulate(len(line.encode()) for line in lines)
        return "".join(line for line, size in zip(lines, sizes) if size <= MOST_BYTES)

    @property
    def note(self) -> str:
        """Some versions of perf (7.3 is one) lose the stacks of some programs: their time is counted, and this said."""
        share = self._unread / max(self.stacks.total(), 1)
        return f"perf could not read {share:.0%} of the stacks" if share > _WORTH_SAYING else ""

    def _end(self) -> None:
        if self._thread and self._thread not in _BEFORE:
            self._unread += not self._frames
            ours = tuple(self._ours)
            if ours and (ours in self.hits or len(self.hits) < _MOST_STACKS):
                self.hits[ours] += 1
            stack = (_clean(self._thread), *(reversed(self._frames) if self._frames else (_UNREAD,)))
            if stack in self.stacks or len(self.stacks) < _MOST_STACKS:
                self.stacks[stack] += 1
        self._thread, self._frames, self._ours = "", [], []

    def _note_place(self, frame: re.Match[str]) -> None:
        if len(self._ours) < _MOST_OURS and frame[2] is not None and self._is_ours(file := _FILE.split(frame[1])[-1]):
            # What called another goes on after the call: the byte before is of the call itself.
            self._ours.append((file, max(int(frame[2], 16) - bool(self._frames), 0)))


def _name(said: str) -> str:
    """`function (file)`; a function without a name is called by its file."""
    name, *file = _FILE.split(said, maxsplit=1)
    if not name or name == "[unknown]":
        file = "".join(file).removesuffix(")").strip("[]")
        return f"[{_clean(pathlib.PurePosixPath(file).name or 'unknown')}]"
    return _clean(name)


def _clean(name: str) -> str:
    return " ".join(name.replace(";", ":").split())


def refused(said: list[str]) -> str:
    """In plain words, when the kernel would not let perf look; "" when that is not it."""
    if not any("perf_event_paranoid" in line or "perf_event_open" in line for line in said):
        return ""
    level = _level()
    if level is not None and level <= 2:
        return "Linux does not let perf look at programs here: a container needs the right to (its CAP_PERFMON capability)"
    return "Linux lets no program be profiled here. `sudo sysctl kernel.perf_event_paranoid=2` allows it until the next start."


def _level() -> int | None:
    try:
        return int(_LEVEL.read_text())
    except (OSError, ValueError):
        return None
