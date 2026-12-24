"""Where lines of a text were in an older version of it."""

from __future__ import annotations

import difflib


def lines_before(old: str, new: str, first: int, last: int) -> tuple[int, int] | None:
    """The lines of `old` that the lines `first` to `last` of `new` (from 1, both included) come from; None when all
    of them are new. A line changed since counts as those it replaced."""
    before, after = _lines(old), _lines(new)
    head = _same(before, after)
    tail = _same(before[head:][::-1], after[head:][::-1])
    middle = difflib.SequenceMatcher(None, before[head : len(before) - tail], after[head : len(after) - tail])
    blocks = [
        ("equal", 0, head, 0, head),
        *((kind, a + head, b + head, c + head, d + head) for kind, a, b, c, d in middle.get_opcodes()),
        ("equal", len(before) - tail, len(before), len(after) - tail, len(after)),
    ]
    found = []
    for kind, a, b, c, d in blocks:
        start, end = max(c, first - 1), min(d, last)  # of the lines asked for, those in this block
        if start < end and a < b:
            found += [a + start - c, a + end - c] if kind == "equal" else [a, b]
    return (min(found) + 1, max(found)) if found else None


def _lines(text: str) -> list[str]:
    """As git counts them: str.splitlines also cuts at form feeds and others."""
    return text.replace("\r\n", "\n").removesuffix("\n").split("\n")


def _same(one: list[str], other: list[str]) -> int:
    """How many lines both start with."""
    return next((i for i, (a, b) in enumerate(zip(one, other)) if a != b), min(len(one), len(other)))
