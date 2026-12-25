"""A Mermaid block diagram drawn as an SVG: each block in the columns the text gives it, and straight arrows between them."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass

from candide.core.mermaid.model import Blocks, Cell, CellLink
from candide.core.svg_marks import LINE, MARGIN, TEXT, WIDTH, Look, draw_box, draw_line, draw_shape, draw_text, shortened, svg_page
from candide.core.svg_text import text_width

_TALL, _LOWEST, _TALLEST = 44.0, 26.0, 2600.0  # a block; one of many; all of them, were they in one column
_GAP, _PADDING, _HEAD = 14.0, 10.0, 9.0


@dataclass(frozen=True)
class _Place:
    cell: Cell
    x: float
    y: float
    width: float
    height: float

    @property
    def middle(self) -> tuple[float, float]:
        return self.x + self.width / 2, self.y + self.height / 2


def summary(blocks: Blocks) -> str:
    return f"Block diagram of {count(blocks)} blocks"


def count(blocks: Blocks) -> int:
    return sum(cell.shape != "group" for cell, _group in _named(blocks.root))


def table(blocks: Blocks) -> list[list[str]]:
    labels = {cell.id: cell.label or cell.id for cell, _group in _named(blocks.root)}
    rows = []
    for cell, group in _named(blocks.root):
        targets = [f"{labels[link.target]} ({link.label})" if link.label else labels[link.target] for link in blocks.links if link.source == cell.id]
        rows.append([labels[cell.id], group.label or group.id, ", ".join(targets)])
    return [["", "In", "Leads to"], *rows]


def _named(group: Cell) -> Iterator[tuple[Cell, Cell]]:
    """All the blocks that have a name, however deep, each with its group."""
    for cell in group.cells:
        if cell.id:
            yield cell, group
        yield from _named(cell)


def drawn(blocks: Blocks, look: Look) -> str:
    tall = max(_LOWEST, min(_TALL, _TALLEST / max(count(blocks), 1)))
    height, places = _laid_out(blocks.root, MARGIN, MARGIN, WIDTH - 2 * MARGIN, tall)
    by_name = {place.cell.id: place for place in places if place.cell.id}
    parts = [*(_block(place, look) for place in places), *(_link(link, by_name, look) for link in blocks.links)]
    return svg_page(height + 2 * MARGIN, parts, look)


def _laid_out(group: Cell, x: float, y: float, width: float, tall: float) -> tuple[float, list[_Place]]:
    """How tall its rows are together, and where each block goes: a group before what it holds."""
    columns = group.columns or max(sum(cell.span for cell in group.cells), 1)
    step, top, places = (width + _GAP) / columns, y, []
    for row in _rows(group.cells, columns):
        inside = [_placed(cell, x + step * at, top, max(step * span - _GAP, 2), tall) for cell, at, span in row]
        height = max(own.height for own, _held in inside)
        for own, held in inside:
            places += [_Place(own.cell, own.x, own.y, own.width, height), *held]
        top += height + _GAP
    return max(top - _GAP - y, 0), places


def _rows(cells: tuple[Cell, ...], columns: int) -> Iterator[list[tuple[Cell, int, int]]]:
    """Each with its first column and how many it takes; one that has no room left goes on the next row."""
    row, at = [], 0
    for cell in cells:
        span = max(1, min(cell.span, columns))
        if row and at + span > columns:
            yield row
            row, at = [], 0
        row.append((cell, at, span))
        at += span
    if row:
        yield row


def _placed(cell: Cell, x: float, y: float, width: float, tall: float) -> tuple[_Place, list[_Place]]:
    if cell.shape != "group":
        return _Place(cell, x, y, width, tall), []
    title = LINE if cell.label else 0.0
    height, held = _laid_out(cell, x + _PADDING, y + _PADDING + title, max(width - 2 * _PADDING, 2), tall)
    return _Place(cell, x, y, width, height + 2 * _PADDING + title), held


def _block(place: _Place, look: Look) -> str:
    cell, (middle, centre) = place.cell, place.middle
    if cell.shape == "space":
        return ""
    if cell.shape == "group":
        title = draw_text(shortened(cell.label, place.width - 8), middle, place.y + _PADDING + LINE / 2, look.soft, anchor="middle") if cell.label else ""
        return draw_box(place.x, place.y, place.width, place.height, "none", 6, look.grid) + title
    room = place.width - (2 * _HEAD + 8 if cell.shape in ("arrow", "diamond") else 8)
    return _outline(place, look) + draw_text(shortened(cell.label, room), middle, centre, look.ink, anchor="middle")


def _outline(place: _Place, look: Look) -> str:
    cell = place.cell
    if cell.shape in ("arrow", "diamond"):  # a true diamond has no room for its words
        return draw_shape(_pointed(place, cell.points or ("left", "right")), look.grid)
    return draw_box(place.x, place.y, place.width, place.height, look.grid, place.height / 2 if cell.shape == "round" else 4)


def _pointed(place: _Place, ends: tuple[str, ...]) -> list[tuple[float, float]]:
    """A box whose sides named in `ends` end in a point."""
    (middle, centre), right, bottom = place.middle, place.x + place.width, place.y + place.height
    deep = min(place.width, place.height) / 3
    x1, x2 = place.x + deep * ("left" in ends), right - deep * ("right" in ends)
    y1, y2 = place.y + deep * ("up" in ends), bottom - deep * ("down" in ends)
    points = {"up": (middle, place.y), "right": (right, centre), "down": (middle, bottom), "left": (place.x, centre)}
    corners = zip([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], points.items())
    return list(itertools.chain.from_iterable([corner, point] if end in ends else [corner] for corner, (end, point) in corners))


def _link(link: CellLink, places: dict[str, _Place], look: Look) -> str:
    source, target = places[link.source], places[link.target]
    start, end = _edge(source, target.middle), _edge(target, source.middle)
    line = draw_line([start, end], look.soft, 3 if link.style == "thick" else 1.5, dashed=link.style == "dashed")
    heads = [_head(start, end, look)] * link.has_head + [_head(end, start, look)] * link.both_ways
    return line + "".join(heads) + (_label(link.label, (start[0] + end[0]) / 2, (start[1] + end[1]) / 2, look) if link.label else "")


def _edge(place: _Place, towards: tuple[float, float]) -> tuple[float, float]:
    """Where a line from its middle leaves it."""
    (x, y), across, down = place.middle, towards[0] - place.middle[0], towards[1] - place.middle[1]
    out = max(abs(across) / (place.width / 2), abs(down) / (place.height / 2))
    return (x + across / out, y + down / out) if out > 1 else (x, y)


def _head(start: tuple[float, float], end: tuple[float, float], look: Look) -> str:
    turn = math.atan2(end[1] - start[1], end[0] - start[0])
    back = [(end[0] - _HEAD * math.cos(turn + side), end[1] - _HEAD * math.sin(turn + side)) for side in (0.45, -0.45)]
    return draw_shape([end, *back], look.soft)


def _label(label: str, x: float, y: float, look: Look) -> str:
    label = shortened(label, 160)
    width = text_width(label, TEXT) + 6
    return draw_box(x - width / 2, y - LINE / 2, width, LINE, look.background) + draw_text(label, x, y, look.ink, anchor="middle")
