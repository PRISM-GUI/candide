"""The widgets of the window of a program made with PRISM, one inside the other: what holds what, from the flat list the
picture of the window comes with."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

_TOLERANCE = 1  # pixel on each side: PRISM rounds the places it gives


@dataclass(frozen=True)
class Node:
    index: int  # in the flat list
    parent: int | None  # the index of the last one before it that holds it; None: a root


def nested(widgets: Sequence[Mapping]) -> list[Node]:
    """What holds each widget, walked once: the ones that may hold the next are open on a stack.

    The list is not always a walk of the tree: the widgets of a popup may come after those of the window it stands on, and
    one of those is then a root, or is put under another. That is near enough for a popup."""
    nodes: list[Node] = []
    open_around: list[int] = []
    for index, widget in enumerate(widgets):
        while open_around and not _holds(widgets[open_around[-1]], widget):
            open_around.pop()
        nodes.append(Node(index, open_around[-1] if open_around else None))
        open_around.append(index)
    return nodes


def size_of(widget: Mapping) -> str:
    return f"{round(widget['width'])} \u00d7 {round(widget['height'])}"


def _sides(widget: Mapping) -> tuple[float, float, float, float]:
    left, top = widget["x"], widget["y"]
    return left, top, left + widget["width"], top + widget["height"]


def _holds(outer: Mapping, inner: Mapping) -> bool:
    outer_left, outer_top, outer_right, outer_bottom = _sides(outer)
    inner_left, inner_top, inner_right, inner_bottom = _sides(inner)
    return (
        outer_left - _TOLERANCE <= inner_left
        and outer_top - _TOLERANCE <= inner_top
        and inner_right <= outer_right + _TOLERANCE
        and inner_bottom <= outer_bottom + _TOLERANCE
    )
