"""What ninja did, from its `.ninja_log`: how long each output took, and which ones a build made."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import PurePath
from typing import NamedTuple

_LONG_BUILD = 20.0  # seconds: of a shorter one nobody asks what took the time
_FIELDS = 5  # start, end (ms since the build began), mtime, output, command hash


class Step(NamedTuple):
    start: int
    end: int
    mtime: str
    command: str

    @property
    def seconds(self) -> float:
        return (self.end - self.start) / 1000


def read_steps(text: str | None) -> dict[str, Step]:
    """Output -> its latest step; ninja appends, so the last line of an output wins."""
    steps = {}
    for line in (text or "").splitlines():
        fields = line.split("\t")
        if line.startswith("#") or len(fields) != _FIELDS:
            continue
        start, end, mtime, output, command = fields
        if start.isdigit() and end.isdigit():
            steps[output] = Step(int(start), int(end), mtime, command)
    return steps


def made(before: dict[str, Step], after: dict[str, Step]) -> dict[str, Step]:
    """The steps a build ran, from the log before and after it."""
    return {output: step for output, step in after.items() if before.get(output) != step}


def longest(ran: dict[str, Step], sources: Mapping[str, str], seconds: float) -> str:
    """The two files that took the most of a long build, in words; `sources`: output -> what it is compiled from."""
    files = sorted(((step.seconds, sources[output]) for output, step in ran.items() if output in sources), reverse=True)
    if seconds < _LONG_BUILD or len(files) < 3:
        return ""
    return "longest " + ", ".join(f"{PurePath(path).name} {took:.0f} s" for took, path in files[:2])
