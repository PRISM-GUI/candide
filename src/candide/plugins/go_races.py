"""What go's own detector says, as `go test -race` prints it: two goroutines used the same memory at once, and one of them wrote.
Where that was, where the other access was and where each goroutine was started.

https://go.dev/doc/articles/race_detector"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator

WORDS = "two goroutines use the same memory at once, and one writes"
DETECTED = "race detected during execution of test"  # all that the test itself says of it
_BEGINS = "WARNING: DATA RACE"
_ENDS = re.compile(r"=+")
_BEFORE = re.compile(r"Previous (?:atomic )?(?P<how>read|write) at 0x[\da-f]+ by (?P<who>(?:main )?goroutine(?: \d+)?):")
_STARTED = re.compile(r"(?P<who>Goroutine \d+)(?: \([^)]*\))? created at:")
_CALL = re.compile(r"(?P<file>.+\.go):(?P<line>\d+)(?: \+0x[\da-f]+)?")  # the line under the name of a function
_DONE = {"read": "read", "write": "written"}

Place = tuple[str, int]
Race = tuple[Place, str, list[str]]


def races_of(lines: Iterable[str], place_of: Callable[[str, int], Place | None]) -> list[Race]:
    """Each race at the project's own line, once, with its notes. `place_of`: where a file and a line, from 1, are in the project; None
    elsewhere: go's own files, those it makes."""
    found: dict[Place, Race] = {}
    for first, *others in _reports(lines):
        if place := _place(first, place_of):
            found.setdefault(place, (place, WORDS, [note for block in others if (note := _note(block, place_of))]))
    return list(found.values())


def _reports(lines: Iterable[str]) -> Iterator[list[list[str]]]:
    """The blocks of each: an access or the start of a goroutine, then the calls that led to it."""
    blocks: list[list[str]] = []
    for line in map(str.strip, lines):
        if line == _BEGINS:
            blocks = [[]]
        elif blocks and _ENDS.fullmatch(line):
            yield blocks
            blocks = []
        elif blocks and line:
            blocks[-1].append(line)
        elif blocks:
            blocks.append([])
    if blocks and blocks[0]:  # the program ended before it had said all
        yield blocks


def _place(block: list[str], place_of: Callable[[str, int], Place | None]) -> Place | None:
    calls = (place_of(match["file"], int(match["line"])) for match in map(_CALL.fullmatch, block) if match)
    return next(filter(None, calls), None)


def _note(block: list[str], place_of: Callable[[str, int], Place | None]) -> str:
    if not block or (place := _place(block, place_of)) is None:
        return ""
    if match := _BEFORE.fullmatch(block[0]):
        said = f"{_DONE[match['how']]} before by {match['who']}"
    elif match := _STARTED.fullmatch(block[0]):
        said = f"{match['who'].lower()} started here"
    else:
        return ""
    return f"{place[0]}:{place[1] + 1}:1: {said}"
