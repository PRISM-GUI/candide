"""A Mermaid block diagram drawn as an SVG: each block in the columns the text gives it, and arrows between them, round the others."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass

from candide.core.mermaid.model import Blocks, Cell, CellLink
from candide.core.svg_marks import (
    LINE, MARGIN, TEXT, WIDTH, Look, draw_box, draw_head, draw_line, draw_shape, draw_text, shortened, svg_page, widest,
)
from candide.core.svg_routes import SIDES, Area, End, Point, places_for_words, routes
from candide.core.svg_text import text_width

_TALL, _LOWEST, _TALLEST = 44.0, 26.0, 2600.0  # a block; one of many; all of them, were they in one column
_LEAST, _MOST, _SPACE = 70.0, 280.0, 24.0  # how wide a block asks to be; a column that holds nothing
_GAP, _PADDING, _POINT = 14.0, 10.0, 9.0
_ROOM_FOR_ARROWS, _LONGEST_WORDS = 34.0, 160.0


@dataclass(frozen=True)
class _Place:
    cell: Cell
    x: float
    y: float
    width: float
    height: float

    @property
    def middle(self) -> Point:
        return self.x + self.width / 2, self.y + self.height / 2

    @property
    def area(self) -> Area:
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass(frozen=True)
class _Style:
    """What is the same for the whole drawing."""

    tall: float  # a block
    across: float  # between two columns
    down: float  # between two rows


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
    style = _style(blocks)
    width = min(_wanted(blocks.root, style), WIDTH - 2 * MARGIN)
    height, places = _laid_out(blocks.root, (WIDTH - width) / 2, MARGIN, width, style)
    groups, leaves = ([place for place in places if (place.cell.shape == "group") == is_group] for is_group in (True, False))
    parts = [*(_block(place, look) for place in groups), *_links(blocks.links, places, look), *(_block(place, look) for place in leaves)]
    return svg_page(height + 2 * MARGIN, parts, look)


def _style(blocks: Blocks) -> _Style:
    tall = max(_LOWEST, min(_TALL, _TALLEST / max(count(blocks), 1)))
    if not blocks.links:
        return _Style(tall, _GAP, _GAP)
    words = widest((link.label for link in blocks.links), _LONGEST_WORDS)
    return _Style(tall, max(_ROOM_FOR_ARROWS, words + 24 if words else 0), _ROOM_FOR_ARROWS + (LINE if words else 0))


def _wanted(cell: Cell, style: _Style) -> float:
    """How wide its words, or the blocks in it, ask it to be."""
    if cell.shape == "space":
        return _SPACE
    if cell.shape == "group":
        columns = _asked_columns(cell, style)
        return max(sum(columns) + style.across * (len(columns) - 1), text_width(cell.label, TEXT)) + 2 * _PADDING
    return min(max(text_width(cell.label, TEXT) + 2 * _around_words(cell) + 12, _LEAST), _MOST)


def _around_words(cell: Cell) -> float:
    return _POINT + 8 if cell.shape in ("arrow", "diamond") else 8


def _asked_columns(group: Cell, style: _Style) -> list[float]:
    """Each as wide as its widest block; one over several columns widens them all alike."""
    count = group.columns or max(sum(cell.span for cell in group.cells), 1)
    columns = [_SPACE] * count
    placed = [place for row in _rows(group.cells, count) for place in row]
    for cell, at, span in sorted(placed, key=lambda place: place[2]):
        lacking = _wanted(cell, style) - sum(columns[at : at + span]) - style.across * (span - 1)
        for column in range(at, at + span):
            columns[column] += max(lacking, 0) / span
    return columns


def _columns(group: Cell, width: float, style: _Style) -> tuple[list[float], float]:
    """Those that fill `width`, and what is between two of them."""
    asked = _asked_columns(group, style)
    across = min(style.across, width / (2 * len(asked)))
    left, whole = width - across * (len(asked) - 1), sum(asked)
    if whole > left:
        return [column * left / whole for column in asked], across
    return [column + (left - whole) / len(asked) for column in asked], across


def _laid_out(group: Cell, x: float, y: float, width: float, style: _Style) -> tuple[float, list[_Place]]:
    """How tall its rows are together, and where each block goes: a group before what it holds."""
    columns, across = _columns(group, width, style)
    starts = [x, *(x + at * across + before for at, before in enumerate(itertools.accumulate(columns), 1))]
    top, places = y, []
    for row in _rows(group.cells, len(columns)):
        inside = [_placed(cell, starts[at], top, sum(columns[at : at + span]) + across * (span - 1), style) for cell, at, span in row]
        height = max(own.height for own, _held in inside)
        for own, held in inside:
            places += [_Place(own.cell, own.x, own.y, own.width, height), *held]
        top += height + style.down
    return max(top - style.down - y, 0), places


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


def _placed(cell: Cell, x: float, y: float, width: float, style: _Style) -> tuple[_Place, list[_Place]]:
    if cell.shape != "group":
        return _Place(cell, x, y, width, style.tall), []
    title = LINE if cell.label else 0.0
    height, held = _laid_out(cell, x + _PADDING, y + _PADDING + title, max(width - 2 * _PADDING, 2), style)
    return _Place(cell, x, y, width, height + 2 * _PADDING + title), held


def _block(place: _Place, look: Look) -> str:
    cell, (middle, centre) = place.cell, place.middle
    if cell.shape == "space":
        return ""
    if cell.shape == "group":
        title = draw_text(shortened(cell.label, place.width - 8), middle, place.y + _PADDING + LINE / 2, look.soft, anchor="middle") if cell.label else ""
        return draw_box(place.x, place.y, place.width, place.height, "none", 6, look.grid) + title
    room = place.width - 2 * _around_words(cell) + 8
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


def _links(links: tuple[CellLink, ...], places: list[_Place], look: Look) -> list[str]:
    by_name = {place.cell.id: place for place in places if place.cell.id}
    boxes = [_title_area(place) if place.cell.shape == "group" else place.area for place in places if place.cell.shape != "space"]
    found = routes([_ends(by_name[link.source], by_name[link.target], _like(link, at)) for at, link in enumerate(links)], boxes)
    said = [shortened(link.label, _LONGEST_WORDS) for link in links]
    areas = places_for_words(found, [text_width(words, TEXT) + 4 if words else 0 for words in said], LINE, boxes)
    words = [_words(each, area, look) for each, area in zip(said, areas) if each]
    return [*(_link(link, route, look) for link, route in zip(links, found)), *words]


def _words(said: str, area: Area, look: Look) -> str:
    left, top, right, bottom = area
    return draw_box(left, top, right - left, bottom - top, look.background) + draw_text(said, left + 2, (top + bottom) / 2, look.ink)


def _title_area(group: _Place) -> Area:
    half = min(text_width(group.cell.label, TEXT), group.width - 8) / 2
    return group.middle[0] - half, group.y + _PADDING, group.middle[0] + half, group.y + _PADDING + (LINE if group.cell.label else 0)


def _like(link: CellLink, at: int) -> str:
    """Of an arrow that says something of its own, or goes both ways: like no other."""
    return f"arrow {at}" if link.both_ways or link.label else link.style


def _ends(source: _Place, target: _Place, like: str) -> tuple[End, End]:
    if source is target:
        return _end(source, target, like, ("right",)), _end(target, source, like, ("down",))
    return _end(source, target, like), _end(target, source, like)


def _end(place: _Place, other: _Place, like: str, sides: tuple[str, ...] = tuple(SIDES)) -> End:
    """One with points or round ends is reached in the middle of these, as anywhere else there is a gap."""
    corner = place.height / 2 if place.cell.shape in ("round", "diamond", "arrow") else 5.0
    return End(place.area, sides, holds_other=_holds(place, other), like=like, corner=corner)


def _holds(place: _Place, other: _Place) -> bool:
    return place.cell.shape == "group" and any(cell is other.cell for cell, _group in _named(place.cell))


def _link(link: CellLink, route: list[Point], look: Look) -> str:
    line = draw_line(route, look.soft, 3 if link.style == "thick" else 1.5, dashed=link.style == "dashed")
    heads = [draw_head(route[-2], route[-1], look.soft)] * link.has_head + [draw_head(route[1], route[0], look.soft)] * link.both_ways
    return line + "".join(heads)
