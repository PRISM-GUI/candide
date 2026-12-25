"""A Mermaid radar drawn as an SVG: an axis for each name around a middle, and a shape for each curve."""

from __future__ import annotations

import math

from candide.core.chart_svg import number, round_step
from candide.core.mermaid.model import Radar
from candide.core.svg_marks import (
    LINE, MARGIN, TEXT, WIDTH, Look, draw_dot, draw_legend, draw_line, draw_shape, draw_text, draw_title, shortened, svg_page,
)

_RADIUS, _FAR, _SMALL = 220.0, 14.0, 11.0  # of the rim; of a name from it; the letters of the scale
_ROUND = 72  # corners of a circle
_FEW = 100  # points: each has its dot

Point = tuple[float, float]


def summary(radar: Radar) -> str:
    curves = len(radar.curves)
    return f"Radar of {curves} curve{'s' * (curves > 1)} on {len(radar.axes)} axes"


def count(radar: Radar) -> int:
    return sum(len(curve.values) for curve in radar.curves)


def table(radar: Radar) -> list[list[str]]:
    rows = zip(radar.axes, *(map(number, curve.values) for curve in radar.curves))
    return [["", *(curve.name for curve in radar.curves)], *map(list, rows)]


def drawn(radar: Radar, look: Look) -> str:
    top, title = draw_title(radar.title, look)
    legend = ""
    if radar.has_legend:
        top, legend = draw_legend([(curve.name, colour, 10) for curve, colour in zip(radar.curves, look.colours)], top, look)
    middle = (WIDTH / 2, top + _FAR + LINE + _RADIUS)
    rings = _rings(radar)
    parts = [title, legend, *_web(radar, rings, middle, look), *_curves(radar, rings, middle, look), *_names(radar, middle, look)]
    return svg_page(middle[1] + _RADIUS + _FAR + LINE + MARGIN, [*parts, *_scale(rings, middle, look)], look)


def _rings(radar: Radar) -> list[float]:
    """What the middle and each ring stand for: as asked, or round numbers around the values."""
    values = [value for curve in radar.curves for value in curve.values]
    low = min(radar.low, *values) if radar.high is None else radar.low
    if radar.high is not None:
        return [low + (radar.high - low) * at / radar.ticks for at in range(radar.ticks + 1)]
    high = max(values) if max(values) - low > 1e-9 * max(abs(low), abs(max(values)), 1e-290) else low + (abs(low) or 1.0)
    step = round_step((high - low) / radar.ticks)
    first = math.floor(low / step)
    return [step * at for at in range(first, max(math.ceil(high / step - 1e-9), first + 1) + 1)]


def _at(middle: Point, turn: float, far: float) -> Point:
    """`turn`: 0 to 1, from the top and to the right."""
    return middle[0] + far * math.sin(2 * math.pi * turn), middle[1] - far * math.cos(2 * math.pi * turn)


def _web(radar: Radar, rings: list[float], middle: Point, look: Look) -> list[str]:
    corners = len(radar.axes) if radar.polygon else _ROUND
    ring = [[_at(middle, at / corners, _RADIUS * step / (len(rings) - 1)) for at in range(corners + 1)] for step in range(1, len(rings))]
    axes = [[middle, _at(middle, at / len(radar.axes), _RADIUS)] for at in range(len(radar.axes))]
    return [draw_line(points, look.grid, 1) for points in [*ring, *axes]]


def _curves(radar: Radar, rings: list[float], middle: Point, look: Look) -> list[str]:
    shapes = [[_at(middle, at / len(radar.axes), _far(value, rings)) for at, value in enumerate(curve.values)] for curve in radar.curves]
    coloured = list(zip(shapes, look.colours))
    has_dots = count(radar) <= _FEW
    return [
        *(draw_shape(points, colour, opacity=0.14) for points, colour in coloured),
        *(draw_line([*points, points[0]], colour, 2) for points, colour in coloured),
        *(draw_dot(x, y, 4, colour, look.background) for points, colour in coloured for x, y in points if has_dots),
    ]


def _far(value: float, rings: list[float]) -> float:
    return _RADIUS * min(max((value - rings[0]) / (rings[-1] - rings[0]), 0), 1)


def _scale(rings: list[float], middle: Point, look: Look) -> list[str]:
    """Beside the first axis, as many as have room."""
    apart = _RADIUS / (len(rings) - 1)
    every = math.ceil(LINE / apart)
    return [
        draw_text(number(value), middle[0] - 5, middle[1] - apart * at, look.soft, size=_SMALL, anchor="end") for at, value in enumerate(rings) if at % every == 0
    ]


def _names(radar: Radar, middle: Point, look: Look) -> list[str]:
    """Beside the rim; the ones of a side keep a line between them."""
    count = len(radar.axes)
    places = [(name, _at(middle, at / count, _RADIUS + _FAR), at / count) for at, name in enumerate(radar.axes)]
    upright = [(name, x, y + (LINE / 2 if turn else -LINE / 2)) for name, (x, y), turn in places if turn in (0, 0.5)]
    parts = [draw_text(shortened(name, WIDTH / 2), x, y, look.ink, anchor="middle") for name, x, y in upright]
    for anchor, side in (("start", [each for each in places if 0 < each[2] < 0.5]), ("end", [each for each in places if each[2] > 0.5][::-1])):
        heights = _apart([y for _name, (_x, y), _turn in side], middle[1])
        for (name, (x, _y), _turn), y in zip(side, heights):
            room = (WIDTH - x if anchor == "start" else x) - MARGIN / 2
            parts.append(draw_text(shortened(name, room, TEXT), x, y, look.ink, anchor=anchor))
    return parts


def _apart(heights: list[float], middle: float) -> list[float]:
    """Those over the middle are moved up, those under it down, until no two lines touch."""
    over, under = [y for y in heights if y < middle], [y for y in heights if y >= middle]
    moved: list[float] = []
    for y in under:
        moved.append(max(y, moved[-1] + LINE) if moved else y)
    raised: list[float] = []
    for y in reversed(over):
        raised.append(min(y, raised[-1] - LINE) if raised else min(y, *(at - LINE for at in moved[:1])))
    return [*reversed(raised), *moved]
