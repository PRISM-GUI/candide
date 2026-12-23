"""Which words of some lines changed, for a diff to mark. Pure."""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from difflib import SequenceMatcher

Word = tuple[int, int, int]  # line, first byte, the byte after

_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")
_MOST_TOKENS = 1500  # comparing takes the square of it
_ALIKE = 0.5  # below, everything changed: marking most words says nothing
_WHOLE = 0.9  # a mark on this much of a line is one on all of it
_NEAR = 1  # two marks with this much between them are one


def changed_words(old: Sequence[str], new: Sequence[str]) -> tuple[list[Word], list[Word]]:
    """What the lines `old` lost and what the lines `new` got; nothing when they have little in common."""
    before, after = _TOKEN.findall("\n".join(old)), _TOKEN.findall("\n".join(new))
    if not before or not after or len(before) + len(after) > _MOST_TOKENS:
        return [], []
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    if matcher.ratio() < _ALIKE:
        return [], []
    changes = [(a, b, c, d) for tag, a, b, c, d in matcher.get_opcodes() if tag != "equal"]
    return (
        _words(before, [(a, b) for a, b, _, _ in changes], old),
        _words(after, [(c, d) for _, _, c, d in changes], new),
    )


def _words(tokens: list[str], spans: list[tuple[int, int]], lines: Sequence[str]) -> list[Word]:
    starts = [0]
    for token in tokens:
        starts.append(starts[-1] + len(token))
    marks: list[Word] = []
    for line, first, last in _by_line([(starts[a], starts[b]) for a, b in spans], lines):
        if marks and marks[-1][0] == line and first - marks[-1][2] <= _NEAR:
            first = marks.pop()[1]
        marks.append((line, first, last))
    marks = [(line, first, last) for line, first, last in marks if _says_something(lines[line], first, last)]
    return [
        (line, len(lines[line][:first].encode()), len(lines[line][:last].encode())) for line, first, last in marks
    ]


def _says_something(line: str, first: int, last: int) -> bool:
    """Not nearly the whole line, whose colour says as much, nor spaces."""
    marked = len(line[first:last].strip())
    return 0 < marked < _WHOLE * len(line.strip())


def _by_line(spans: list[tuple[int, int]], lines: Sequence[str]) -> Iterator[Word]:
    """Spans of the joined lines, cut at the line ends."""
    start = 0
    for number, line in enumerate(lines):
        end = start + len(line)
        for first, last in spans:
            if first < end and last > start:
                yield number, max(first, start) - start, min(last, end) - start
        start = end + 1
