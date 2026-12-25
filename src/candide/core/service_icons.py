"""The pictures of an architecture's services, of the few shapes PRISM and every viewer draw alike."""

from __future__ import annotations

import math

from candide.core.svg_marks import Look, draw_box, draw_line, draw_shape, draw_text, shortened

ICON = 34.0  # its height

Point = tuple[float, float]


def draw_icon(name: str, middle: Point, room: float, look: Look) -> str:
    """Or the name of one that is not drawn, as `aws-s3` of a pack of icons."""
    if name in _ICONS:
        return _ICONS[name](*middle, look.colours[0], look.grid)
    return draw_text(shortened(name.rpartition(":")[2], room), *middle, look.soft, anchor="middle") if name else _box(*middle, look.colours[0], look.grid)


def _box(x: float, y: float, colour: str, _under: str) -> str:
    return draw_box(x - 13, y - 13, 26, 26, "none", 4, colour)


def _server(x: float, y: float, colour: str, under: str) -> str:
    units = [draw_box(x - 15, y + top, 30, 9, colour, 2) + draw_box(x - 11, y + top + 3, 3, 3, under) for top in (-16, -5, 6)]
    return "".join(units)


def _ring(x: float, y: float, across: float, down: float, first: float = 0, last: float = 1) -> list[Point]:
    """`first` and `last`: the part of it, from its right and downwards."""
    turns = [2 * math.pi * (first + (last - first) * at / 32) for at in range(33)]
    return [(x + across * math.cos(turn), y + down * math.sin(turn)) for turn in turns]


def _database(x: float, y: float, colour: str, under: str) -> str:
    body = [*_ring(x, y - 11, 14, 5, 0.5, 1), *_ring(x, y + 11, 14, 5, 0, 0.5)]
    return draw_shape(body, colour) + "".join(draw_line(_ring(x, y + at, 14, 5, 0, 0.5), under, 2) for at in (-11, -3, 5))


def _disk(x: float, y: float, colour: str, under: str) -> str:
    return draw_shape(_ring(x, y, 16, 16), colour) + draw_shape(_ring(x, y, 5, 5), under) + draw_shape(_ring(x, y, 2, 2), colour)


def _internet(x: float, y: float, colour: str, _under: str) -> str:
    lines = [_ring(x, y, 16, 16), _ring(x, y, 7, 16), [(x - 16, y), (x + 16, y)], [(x - 14, y - 8), (x + 14, y - 8)], [(x - 14, y + 8), (x + 14, y + 8)]]
    return "".join(draw_line(line, colour, 1.5) for line in lines)


def _cloud(x: float, y: float, colour: str, _under: str) -> str:
    puffs = [_ring(x - 11, y + 4, 8, 8), _ring(x - 2, y - 4, 11, 11), _ring(x + 11, y + 3, 9, 9)]
    return "".join(draw_shape(puff, colour) for puff in puffs) + draw_box(x - 11, y + 3, 22, 9, colour)


_ICONS = {"server": _server, "database": _database, "disk": _disk, "internet": _internet, "cloud": _cloud}
