"""A Mermaid treemap drawn as an SVG: each name as large as its number, inside the one that holds it."""

from __future__ import annotations

import re
from collections.abc import Iterator

from candide.core.chart_svg import number
from candide.core.mermaid.model import Tile, Treemap
from candide.core.svg_marks import LINE, MARGIN, TEXT, WIDTH, Look, draw_box, draw_shape, draw_text, draw_title, shortened, svg_page, wrapped
from candide.core.svg_text import text_width

_HEIGHT, _GAP, _PADDING = 560.0, 3.0, 5.0
_LEAST = 30.0  # wide: a name of a few letters
_DECIMALS = re.compile(r"\.(\d)")

Area = tuple[float, float, float, float]  # left, top, width, height


def summary(treemap: Treemap) -> str:
    return f"Treemap of {count(treemap)} parts"


def count(treemap: Treemap) -> int:
    return sum(not tile.parts for tile, _inside in _all(treemap.tiles))


def table(treemap: Treemap) -> list[list[str]]:
    whole = sum(map(_total, treemap.tiles))
    rows = [[tile.name, " › ".join(inside), _written(_total(tile), treemap.form), f"{100 * _total(tile) / whole:.1f} %"] for tile, inside in _all(treemap.tiles)]
    return [["", "In", "Value", "Share"], *rows]


def _all(tiles: tuple[Tile, ...], inside: tuple[str, ...] = ()) -> Iterator[tuple[Tile, tuple[str, ...]]]:
    for tile in tiles:
        yield tile, inside
        yield from _all(tile.parts, (*inside, tile.name))


def _total(tile: Tile) -> float:
    return tile.value + sum(map(_total, tile.parts))


def _written(value: float, form: str) -> str:
    """As d3's `$,.2f` or `.1%` asks: a sign, thousands apart, decimals, a percentage."""
    decimals = _DECIMALS.search(form)
    sign = "$" if "$" in form else ""
    if "%" in form:
        return f"{100 * value:,.{decimals[1] if decimals else 0}f} %"
    return f"{sign}{value:,.{decimals[1]}f}" if decimals else f"{sign}{number(value)}"


def drawn(treemap: Treemap, look: Look) -> str:
    top, title = draw_title(treemap.title, look)
    level, tiles = 0, treemap.tiles
    while len(tiles) == 1 and tiles[0].parts:  # one colour for all would say nothing
        level, tiles = level + 1, tiles[0].parts
    area = (MARGIN, top, WIDTH - 2 * MARGIN, _HEIGHT)
    return svg_page(top + _HEIGHT + MARGIN, [title, *_inside(treemap, treemap.tiles, area, look, level, look.soft)], look)


def _inside(treemap: Treemap, tiles: tuple[Tile, ...], area: Area, look: Look, level: int, colour: str) -> Iterator[str]:
    """`level`: how much deeper each has a colour of its own."""
    for at, (tile, place) in enumerate(_laid_out(tiles, area)):
        own = look.colours[at % len(look.colours)] if level == 0 else colour
        x, y, width, height = place
        if tile.parts:
            title = _section_title(tile, treemap, place, look)
            yield draw_box(x, y, width, height, "none", 4, own) + title
            under = LINE + 2 if title else 0
            held = (x + _PADDING, y + _PADDING + under, width - 2 * _PADDING, height - 2 * _PADDING - under)
            if min(held[2:]) > 2:
                yield from _inside(treemap, tile.parts, held, look, level - 1, own)
        else:
            corners = [(x, y), (x + width, y), (x + width, y + height), (x, y + height)]
            yield draw_shape(corners, own, opacity=0.4) + _leaf_words(tile, treemap, place, look)


def _section_title(tile: Tile, treemap: Treemap, place: Area, look: Look) -> str:
    x, y, width, height = place
    if width < 2 * _LEAST or height < 3 * LINE:
        return ""
    value = _written(_total(tile), treemap.form) if treemap.shows_values else ""
    room, middle = width - 4 * _PADDING, y + _PADDING + LINE / 2
    has_value = value and text_width(value, TEXT) + _LEAST + 10 < room
    name = shortened(tile.name, room - (text_width(value, TEXT) + 10 if has_value else 0))
    said = draw_text(value, x + width - 2 * _PADDING, middle, look.soft, anchor="end") if has_value else ""
    return draw_text(name, x + 2 * _PADDING, middle, look.ink, bold=True) + said


def _leaf_words(tile: Tile, treemap: Treemap, place: Area, look: Look) -> str:
    """Its name, then its number under it, as far as they fit."""
    x, y, width, height = place
    room, lines = width - 2 * _PADDING, int((height - 4) // LINE)
    if room < _LEAST or not lines:
        return ""
    value = _written(tile.value, treemap.form) if treemap.shows_values and lines > 1 else ""
    value = value if text_width(value, TEXT) <= room else ""
    said = [*((line, look.ink) for line in wrapped(tile.name, room, min(lines - bool(value), 4))), *([(value, look.soft)] if value else [])]
    top = y + _PADDING + LINE / 2 if height > LINE + 2 * _PADDING else y + height / 2
    return "".join(draw_text(line, x + _PADDING + 2, top + LINE * at, colour) for at, (line, colour) in enumerate(said))


def _laid_out(tiles: tuple[Tile, ...], area: Area) -> list[tuple[Tile, Area]]:
    """In rows along the shorter side, the largest first, each row stopped when its tiles would become longer than wide."""
    left = sorted((tile for tile in tiles if _total(tile) > 0), key=_total, reverse=True)
    x, y, width, height = area
    placed: list[tuple[Tile, Area]] = []
    while left:
        whole, short = sum(map(_total, left)), min(width, height)
        scale = width * height / whole
        row = _row([_total(tile) * scale for tile in left], short)
        thick, along = sum(_total(tile) for tile in left[:row]) * scale / short, 0.0
        for tile in left[:row]:
            long = _total(tile) * scale / thick
            place = (x, y + along, thick, long) if width >= height else (x + along, y, long, thick)
            placed.append((tile, _shrunk(place)))
            along += long
        x, y, width, height = (x + thick, y, width - thick, height) if width >= height else (x, y + thick, width, height - thick)
        left = left[row:] if min(width, height) > 0.5 else []
    return placed


def _row(sizes: list[float], short: float) -> int:
    """How many of `sizes` make the row whose worst tile is the nearest to a square."""
    best, count, total = float("inf"), 0, 0.0
    for size in sizes:
        total += size
        thick = total / short
        worst = max(max(thick * thick / each, each / (thick * thick)) for each in (sizes[0], size))
        if worst > best:
            break
        best, count = worst, count + 1
    return count


def _shrunk(place: Area) -> Area:
    x, y, width, height = place
    gap = min(_GAP, width / 3, height / 3)
    return x + gap / 2, y + gap / 2, width - gap, height - gap
