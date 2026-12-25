"""A Neovim buffer as Candide knows it, and how to bring the document and the buffer to the same text.

Places are (line, byte), from 0, as PRISM's documents and Neovim's API have them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from candide.core.edits import changed_span

Place = tuple[int, int]


class Edit(NamedTuple):
    """The text between two places, replaced."""

    start: Place
    end: Place
    text: str


class LineChange(NamedTuple):
    """The lines from `first` to before `last`, replaced."""

    first: int
    last: int
    lines: list[str]


def lines_of(text: str) -> list[str]:
    """As Neovim has them: the line break that ends a file starts no line."""
    return text.removesuffix("\n").split("\n")


@dataclass
class Mirror:
    lines: list[str]
    generation: int = 0  # of the buffer's text: one more each time it is set again
    seen: int = 0  # the changes Neovim has reported since
    waiting: bool = False  # an edit of Candide's is on its way

    def told(self, change: LineChange, count: int) -> bool:
        """A change Neovim made; False when its buffer then has another number of lines than this one."""
        self.seen += 1
        self.lines[change.first : change.last] = change.lines
        self.lines = self.lines or [""]
        return len(self.lines) == count

    def difference(self, text: str) -> LineChange | None:
        """What would make the buffer's text `text`."""
        return line_difference(self.lines, lines_of(text))


def line_difference(old: list[str], new: list[str]) -> LineChange | None:
    if old == new:
        return None
    shorter = min(len(old), len(new))
    first = next((i for i in range(shorter) if old[i] != new[i]), shorter)
    room = shorter - first
    tail = next((i for i in range(room) if old[-1 - i] != new[-1 - i]), room)
    return LineChange(first, len(old) - tail, new[first : len(new) - tail])


def in_document(change: LineChange, before: list[str], text: str) -> LineChange | None:
    """Neovim's change, made to a buffer that had the lines `before`, as one of the document, which may have
    changed meanwhile. None when both changed the same lines: the document wins."""
    own = line_difference(before, lines_of(text))
    if own is None or change.last <= own.first:
        return change
    if change.first < own.last:
        return None
    shift = len(own.lines) - (own.last - own.first)
    return LineChange(change.first + shift, change.last + shift, change.lines)


def edit_of(change: LineChange, lines: list[str]) -> Edit | None:
    """The smallest replacement that makes this change to a text of these lines; None when it changes nothing."""
    first, last, new = change
    if first < last and new:
        span = changed_span("\n".join(lines[first:last]), "\n".join(new))
        if span is None:
            return None
        start, end, text = span
        return Edit((start[0] + first, start[1]), (end[0] + first, end[1]), text)
    if new and first < len(lines):
        return Edit((first, 0), (first, 0), "\n".join(new) + "\n")
    if new:
        at = _end_of(lines, len(lines) - 1)
        return Edit(at, at, "\n" + "\n".join(new))
    if first == last:
        return None
    if last < len(lines):
        return Edit((first, 0), (last, 0), "")
    return Edit(_end_of(lines, first - 1) if first else (0, 0), _end_of(lines, last - 1), "")


def _end_of(lines: list[str], line: int) -> Place:
    return line, len(lines[line].encode("utf-8"))
