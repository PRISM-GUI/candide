"""What ninja did, from its `.ninja_log`: how long each output took, and which ones a build made."""

from __future__ import annotations

from typing import NamedTuple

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
