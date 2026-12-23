"""The lanes of a commit graph, one row at a time from the newest commit down."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class LaneRow:
    """What crosses one commit's row: `lines` are (from lane, to lane, "through" | "above" | "below", color)."""

    dot: int
    color: int
    lines: tuple[tuple[int, int, str, int], ...]


@dataclass
class _Lane:
    waits_for: str  # the commit that ends it, or goes on in it
    color: int


class CommitLanes:
    """Give it the commits in the order of `git log`: a commit before its parents."""

    def __init__(self) -> None:
        self._lanes: list[_Lane | None] = []
        self._colors = 0

    def row(self, sha: str, parents: Sequence[str]) -> LaneRow:
        mine = [i for i, lane in enumerate(self._lanes) if lane is not None and lane.waits_for == sha]
        lines = [(i, i, "through", lane.color) for i, lane in enumerate(self._lanes) if lane is not None and i not in mine]
        dot = mine[0] if mine else self._open(sha)
        color = self._lanes[dot].color
        lines += [(i, dot, "above", self._lanes[i].color) for i in mine]
        for i in (*mine, dot):
            self._lanes[i] = None
        for n, parent in enumerate(dict.fromkeys(parents)):
            lines.append(self._to_parent(dot, parent, color if n == 0 else None))
        while self._lanes and self._lanes[-1] is None:
            self._lanes.pop()
        return LaneRow(dot, color, tuple(lines))

    def _to_parent(self, dot: int, parent: str, color: int | None) -> tuple[int, int, str, int]:
        """`color`: the commit's own, for its first parent, whose lane goes on straight."""
        there = next((i for i, lane in enumerate(self._lanes) if lane is not None and lane.waits_for == parent), None)
        if there is not None:
            return dot, there, "below", self._lanes[there].color if color is None else color
        if color is not None and self._lanes[dot] is None:
            self._lanes[dot] = _Lane(parent, color)
            return dot, dot, "below", color
        opened = self._open(parent)
        return dot, opened, "below", self._lanes[opened].color

    def _open(self, sha: str) -> int:
        lane = _Lane(sha, self._colors)
        self._colors += 1
        if None in self._lanes:
            at = self._lanes.index(None)
            self._lanes[at] = lane
            return at
        self._lanes.append(lane)
        return len(self._lanes) - 1
