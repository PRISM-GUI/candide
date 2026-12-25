"""Linux's `perf`, which notes where a compiled program's time goes: how it is run, and what `perf script` prints,
as folded text (see profiles.py)."""

from __future__ import annotations

import itertools
import pathlib
import re
from collections import Counter

from candide.core.profiles import MOST_BYTES

RATE = 999  # samples a second; not 1000, which would beat with what a program does every millisecond
_MOST_STACKS = 100_000
_DEEPEST = 300
_WORTH_SAYING = 0.05
_LEVEL = pathlib.Path("/proc/sys/kernel/perf_event_paranoid")
_UNREAD = "[stack not read]"
_BEFORE = "perf-exec"  # perf itself, before it becomes the program
# `comm tid`, then a frame a line, the innermost first: `<tab> address function (file)`, then an empty line.
_SAMPLE = re.compile(r"(\S.*?)\s+\d+\s*")
_FRAME = re.compile(r"\s+[0-9a-f]+ (.*)")
_FILE = re.compile(r" \((?=[/\[])")


def record_command(perf: str, data: pathlib.Path, program: list[str]) -> list[str]:
    return [*_record(perf, data), "--", *program]


def join_command(perf: str, data: pathlib.Path, pid: int, seconds: int) -> list[str]:
    """Of a program that runs already."""
    return [*_record(perf, data), "-p", str(pid), "--", "sleep", str(seconds)]


def _record(perf: str, data: pathlib.Path) -> list[str]:
    # -B: reading every library again at the end can take longer than Stop waits
    return [perf, "record", "-F", str(RATE), "--call-graph", "dwarf", "-B", "-o", str(data)]


def script_command(perf: str, data: pathlib.Path) -> list[str]:
    """simplify: functions the compiler put inside others are not told apart (--no-inline): naming them takes perf
    minutes for a large program."""
    return [perf, "script", "-i", str(data), "--no-inline", "-F", "comm,tid,ip,sym,dso"]


class Reader:
    """Takes what `perf script` prints, a line at a time: there can be gigabytes of it."""

    def __init__(self) -> None:
        self.stacks: Counter[tuple[str, ...]] = Counter()
        self._unread = 0
        self._thread = ""
        self._frames: list[str] = []

    def line(self, line: str) -> None:
        if not line.strip():
            self._end()
        elif found := _FRAME.fullmatch(line):
            if self._thread and len(self._frames) < _DEEPEST:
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
        if self._thread and self._thread != _BEFORE:
            self._unread += not self._frames
            stack = (_clean(self._thread), *(reversed(self._frames) if self._frames else (_UNREAD,)))
            if stack in self.stacks or len(self.stacks) < _MOST_STACKS:
                self.stacks[stack] += 1
        self._thread, self._frames = "", []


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
    return (
        "Linux does not let programs be profiled on this computer. An administrator allows it, until the next start, with: "
        "sudo sysctl kernel.perf_event_paranoid=2"
    )


def _level() -> int | None:
    try:
        return int(_LEVEL.read_text())
    except (OSError, ValueError):
        return None
