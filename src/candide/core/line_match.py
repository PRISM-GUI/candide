"""How the lines of a text became those of another, and where some of them were before."""

from __future__ import annotations

import bisect
import difflib
from collections import Counter
from collections.abc import Iterator

_COMPARED_CLOSELY = 250_000  # lines of the one times those of the other: difflib's time grows with it
_LONG = 20_000  # lines: it reads both to the end even when one is short
_DEEPEST = 20  # a text can be made to have thousands, one in the other

Step = tuple[str, int, int, int, int]


def steps(before: list[str], after: list[str]) -> list[Step]:
    """What difflib's `get_opcodes` gives ("equal", "replace", "delete" or "insert", and the lines of each), also for long
    texts that differ much, which take it seconds. There the lines both have once are matched first, and what is between
    them after (https://bramcohen.livejournal.com/73318.html); a long stretch without any was replaced as a whole."""
    found, a, b = [], 0, 0
    for start, end, size in [*_matches(before, after, 0, 0), (len(before), len(after), 0)]:
        if a < start or b < end:
            found.append(("replace" if a < start and b < end else "delete" if a < start else "insert", a, start, b, end))
        a, b = start + size, end + size
        if size and found and found[-1][0] == "equal":  # it goes on
            found[-1] = ("equal", found[-1][1], a, found[-1][3], b)
        elif size:
            found.append(("equal", start, a, end, b))
    return found


def _matches(before: list[str], after: list[str], a: int, b: int, depth: int = 0) -> Iterator[tuple[int, int, int]]:
    """Where the lines are the same, and how many: `before` and `after` begin at the lines `a` and `b` of the whole."""
    head = _same(before, after)
    if head:
        yield a, b, head
    tail = _same(before[head:][::-1], after[head:][::-1])
    old, new = before[head : len(before) - tail], after[head : len(after) - tail]
    if not old or not new:
        pass
    elif len(old) * len(new) <= _COMPARED_CLOSELY and max(len(old), len(new)) <= _LONG:
        blocks = difflib.SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks()
        yield from ((a + head + i, b + head + j, size) for i, j, size in blocks if size)
    elif depth < _DEEPEST and (anchors := _anchors(old, new)):
        i = j = 0
        for next_i, next_j in [*anchors, (len(old), len(new))]:
            yield from _matches(old[i:next_i], new[j:next_j], a + head + i, b + head + j, depth + 1)
            i, j = next_i, next_j
    if tail:
        yield a + len(before) - tail, b + len(after) - tail, tail


def _anchors(old: list[str], new: list[str]) -> list[tuple[int, int]]:
    """The lines that are once in each, those that stayed in their order: the longest rising row."""
    once = {line for line, count in Counter(old).items() if count == 1} & {line for line, count in Counter(new).items() if count == 1}
    place = {line: at for at, line in enumerate(new) if line in once}
    ends: list[int] = []  # the smallest place a row of each length ends at
    rows: list[tuple[int, int, int]] = []  # each line, and the one before it in its row
    last: list[int] = []  # the row of each length, by its last line
    for i, line in enumerate(old):
        if line in once:
            length = bisect.bisect_left(ends, place[line])
            ends[length : length + 1] = [place[line]]
            last[length : length + 1] = [len(rows)]
            rows.append((i, place[line], last[length - 1] if length else -1))
    found, at = [], last[-1] if last else -1
    while at >= 0:
        i, j, at = rows[at]
        found.append((i, j))
    return found[::-1]


def lines_before(old: str, new: str, first: int, last: int) -> tuple[int, int] | None:
    """The lines of `old` that the lines `first` to `last` of `new` (from 1, both included) come from; None when all
    of them are new. A line changed since counts as those it replaced."""
    found = []
    for kind, a, b, c, d in steps(_lines(old), _lines(new)):
        start, end = max(c, first - 1), min(d, last)  # of the lines asked for, those in this block
        if start < end and a < b:
            found += [a + start - c, a + end - c] if kind == "equal" else [a, b]
    return (min(found) + 1, max(found)) if found else None


def _lines(text: str) -> list[str]:
    """As git counts them: str.splitlines also cuts at form feeds and others."""
    return text.replace("\r\n", "\n").removesuffix("\n").split("\n") if text else []


def _same(one: list[str], other: list[str]) -> int:
    """How many lines both start with."""
    return next((i for i, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))
