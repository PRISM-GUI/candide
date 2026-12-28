"""What Ginkgo, a test framework of Go, says of each spec that failed: its reason, then where. go itself sees one test, `TestSuite`. Pure."""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable

Place = tuple[str, int]
_FAILED = re.compile(r"^\s*\[(?:FAILED|PANICKED|TIMEDOUT)\] (?P<said>\S.*)")
_AT = re.compile(r"^\s*In \[\w+\] at: (?P<file>.+?):(?P<line>\d+)(?: @ .*)?$")
_MOST_LINES = 200  # of one reason


def failures(lines: list[str], place_of: Callable[[str, int], Place | None]) -> list[tuple[Place, str]]:
    """`lines` without colours; `place_of`: the project's line, None of another's. A spec is told as it fails and again at the end."""
    found: dict[tuple[Place, str], None] = {}
    for at, line in enumerate(lines):
        if (failed := _FAILED.match(line)) is None:
            continue
        below = lines[at + 1 : at + 1 + _MOST_LINES]
        said = list(itertools.takewhile(lambda each: not _AT.match(each) and not _FAILED.match(each), below))
        where = _AT.match(below[len(said)]) if len(said) < len(below) else None
        if where and (place := place_of(where["file"], int(where["line"]))) is not None:
            found[place, " ".join(" ".join([failed["said"], *said]).split())] = None
    return list(found)
