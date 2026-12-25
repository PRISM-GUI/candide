"""The conflicts that git leaves in a file, found by their markers, and each side of one. Pure: text in, lines out."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

# Git makes those of a conflict inside a conflict longer: exactly seven, then a label or nothing.
_MARKER = re.compile(r"(<{7}|\|{7}|={7}|>{7})(?: (.*?))?\r?")
BEGIN, BASE, MIDDLE, END = "<<<<<<<", "|||||||", "=======", ">>>>>>>"
FIRST, SECOND, BOTH = "first", "second", "both"


@dataclass(frozen=True)
class Conflict:
    """Its lines, from 0."""

    begin: int
    base: int | None  # what both sides changed is between it and `middle`, when git was told to write it
    middle: int
    end: int
    first_label: str = ""
    second_label: str = ""
    sure: bool = True  # False when more than one line may be the one between the sides


def find(text: str) -> list[Conflict]:
    """The whole ones, in their order. One inside another is part of it."""
    conflicts, open_at, marks = [], [], []
    for number, kind, label in _markers(text):
        if kind == BEGIN:
            open_at.append(number)
            if len(open_at) == 1:
                marks = [(number, kind, label)]
        elif not open_at:
            continue
        elif len(open_at) == 1:
            marks.append((number, kind, label))
        if kind == END and open_at:
            open_at.pop()
            if not open_at and (conflict := _conflict(marks)) is not None:
                conflicts.append(conflict)
    return conflicts


def markers_left(text: str) -> bool:
    """Also of a conflict that was half solved by hand. A line of "=" alone may be a title's."""
    return any(kind != MIDDLE for _number, kind, _label in _markers(text))


def take(text: str, conflict: Conflict, which: str) -> tuple[tuple[int, int], tuple[int, int], str]:
    """What to replace when `which` is taken, by its (line, byte) ends, and the text to put there."""
    lines = text.split("\n")
    first = lines[conflict.begin + 1 : conflict.middle if conflict.base is None else conflict.base]
    second = lines[conflict.middle + 1 : conflict.end]
    taken = {FIRST: first, SECOND: second, BOTH: first + second}[which]
    if conflict.end + 1 < len(lines):
        return (conflict.begin, 0), (conflict.end + 1, 0), "".join(f"{line}\n" for line in taken)
    return (conflict.begin, 0), (conflict.end, len(lines[conflict.end].encode())), "\n".join(taken)


def _markers(text: str) -> Iterator[tuple[int, str, str]]:
    for number, line in enumerate(text.split("\n")):
        if line[:7] in (BEGIN, BASE, MIDDLE, END) and (match := _MARKER.fullmatch(line)) is not None:
            yield number, match[1], match[2] or ""


def _conflict(marks: list[tuple[int, str, str]]) -> Conflict | None:
    (begin, _, first), *inside, (end, _, second) = marks
    base = next((number for number, kind, _label in inside if kind == BASE), None)
    middles = [number for number, kind, _label in inside if kind == MIDDLE and (base is None or number > base)]
    if not middles:
        return None
    return Conflict(begin, base, middles[0], end, first, second, sure=len(middles) == 1)
