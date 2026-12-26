"""What is drawn between two axes, in their own measures: lines, dots, bars, cells. Of a Plotly figure."""

from __future__ import annotations

import base64
import itertools
import math
import struct
import zlib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field

from candide.core.plotly_figure import Numbers, colour_at
from candide.core.svg_marks import WIDTH, draw_box, draw_line, draw_shape, draw_text

Place = tuple[float, float]
To = Callable[[float, float], Place]  # from the axes' measures to the drawing
Extent = tuple[Iterable[float], Iterable[float]]
_MOST_ON_LINE, _MOST_DOTS = 2000, 4000
_DASHES = {"dot": "2 4", "dash": "8 5", "longdash": "14 6", "dashdot": "8 5 2 5", "longdashdot": "14 6 2 6"}
_SHADES = 255
HIGHEST = 2000.0  # of a page


@dataclass
class Line:
    points: list[tuple[float | None, float | None]]
    colour: str
    width: float
    dash: str
    fill: list[Place] = field(default_factory=list)  # the other side of what is coloured under it, from its end
    fill_colour: str = ""

    def extent(self) -> Extent:
        whole = [point for point in self.points if None not in point] + self.fill
        return [x for x, _y in whole], [y for _x, y in whole]

    def draw(self, to: To) -> str:
        runs = [list(run) for whole, run in itertools.groupby(self.points, key=lambda point: None not in point) if whole]
        parts = []
        if self.fill and runs:
            parts.append(draw_shape([to(*point) for point in [*_fewer(list(itertools.chain(*runs))), *_fewer(self.fill)]], self.fill_colour, opacity=0.35))
        if self.width > 0:
            style = f'fill="none" stroke="{self.colour}" stroke-width="{self.width:g}" stroke-linejoin="round" stroke-linecap="round"'
            style += f' stroke-dasharray="{_DASHES[self.dash]}"' if self.dash in _DASHES else ""
            for run in runs:
                places = " ".join(f"{x:.1f},{y:.1f}" for x, y in (to(*point) for point in _fewer(run)))
                parts.append(f'<polyline points="{places}" {style}/>')
        return "".join(parts)


def _fewer(points: list[Place]) -> list[Place]:
    """The lowest and the highest of each few neighbours, when there are more than a drawing can show."""
    size = math.ceil(len(points) / (_MOST_ON_LINE / 2))
    if size <= 2:
        return points
    kept = []
    for at in range(0, len(points), size):
        heights = [y for _x, y in points[at : at + size]]
        kept += [points[at + place] for place in sorted({heights.index(min(heights)), heights.index(max(heights))})]
    return [points[0], *kept, points[-1]]


@dataclass
class Dots:
    points: list[Place]
    colours: Sequence[str]
    radii: Sequence[float]
    opacity: float

    def extent(self) -> Extent:
        return [x for x, _y in self.points], [y for _x, y in self.points]

    def draw(self, to: To) -> str:
        """One of those that would hide each other when there are many."""
        placed: dict[tuple, str] = {}
        coarse = 1 if len(self.points) <= _MOST_DOTS else 2
        for point, colour, radius in zip(self.points, itertools.cycle(self.colours), itertools.cycle(self.radii)):
            x, y = to(*point)
            placed[(round(x / coarse), round(y / coarse), radius) if coarse > 1 else (len(placed),)] = f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}" fill="{colour}"/>'
        return f'<g fill-opacity="{self.opacity:g}">{"".join(placed.values())}</g>'


@dataclass
class Bars:
    """Boxes from corner to corner."""

    boxes: list[tuple[float, float, float, float]]
    colours: Sequence[str]
    opacity: float = 1.0

    def extent(self) -> Extent:
        return [x for x0, _y0, x1, _y1 in self.boxes for x in (x0, x1)], [y for _x0, y0, _x1, y1 in self.boxes for y in (y0, y1)]

    def draw(self, to: To) -> str:
        """Of those thinner than a pixel, the longest one at each."""
        drawn: dict[tuple, tuple[float, str]] = {}
        for at, ((x0, y0, x1, y1), colour) in enumerate(zip(self.boxes, itertools.cycle(self.colours))):
            (a, b), (c, d) = to(x0, y0), to(x1, y1)
            wide, high = abs(c - a), abs(d - b)
            gap = 0.5 if wide > 4 else 0
            place = ("x", round(min(a, c))) if wide < 1 < high else ("y", round(min(b, d))) if high < 1 < wide else ("", at)
            if max(wide, high) >= drawn.get(place, (0.0, ""))[0]:
                drawn[place] = max(wide, high), draw_box(min(a, c) + gap, min(b, d), wide - 2 * gap, high, colour)
        return f'<g fill-opacity="{self.opacity:g}">{"".join(box for _long, box in drawn.values())}</g>'


@dataclass
class Strokes:
    """Straight lines of one look: error bars, the arms of a box, lines across the figure."""

    ends: list[tuple[Place, Place]]
    colour: str
    width: float = 1.5
    dashed: bool = False

    def extent(self) -> Extent:
        points = [point for pair in self.ends for point in pair]
        return [x for x, _y in points], [y for _x, y in points]

    def draw(self, to: To) -> str:
        return "".join(draw_line([to(*start), to(*end)], self.colour, self.width, dashed=self.dashed) for start, end in self.ends)


@dataclass
class Shades:
    """What the colours of numbers mean, for the bar beside the figure."""

    scale: list
    low: float
    high: float
    title: str

    def colour(self, value: float | None) -> str:
        return "none" if value is None else "#%02x%02x%02x" % colour_at(self.scale, self.share(value))

    def share(self, value: float) -> float:
        return min(max((value - self.low) / (self.high - self.low), 0.0), 1.0) if self.high > self.low else 0.5


@dataclass
class Cells:
    """A table of numbers as colours."""

    columns: list[float]  # the edges, one more than the cells
    rows: list[float]
    values: list[Numbers]
    shades: Shades
    said: bool = False  # the numbers are written too

    def extent(self) -> Extent:
        return [self.columns[0], self.columns[-1]], [self.rows[0], self.rows[-1]]

    def draw(self, to: To) -> str:
        """As a picture with a pixel for each place of the page: as quick with a million cells, and when a few of them fill it."""
        (left, _), (right, _) = to(self.columns[0], self.rows[0]), to(self.columns[-1], self.rows[0])
        (_, bottom), (_, top) = to(self.columns[0], self.rows[0]), to(self.columns[0], self.rows[-1])
        x, width = _on_page(left, right, WIDTH)
        y, height = _on_page(top, bottom, HIGHEST)
        if width <= 0 or height <= 0:
            return ""
        across = _cell_at([to(edge, self.rows[0])[0] for edge in self.columns], x, width)
        down = _cell_at([to(self.columns[0], edge)[1] for edge in self.rows], y, height)
        lines = {row: self._line(row, across) for row in set(down)}
        palette = b"".join(bytes(colour_at(self.shades.scale, shade / (_SHADES - 1))) for shade in range(_SHADES)) + b"\0\0\0"
        data = base64.b64encode(_png(len(across), [lines[row] for row in down], palette)).decode()
        picture = f'<image x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" preserveAspectRatio="none" href="data:image/png;base64,{data}"/>'
        return picture + (self._words(to) if self.said else "")

    def _line(self, row: int, across: list[int]) -> bytes:
        shades = [_SHADES if value is None else round(self.shades.share(value) * (_SHADES - 1)) for value in self.values[row]]
        shades += [_SHADES] * (len(self.columns) - 1 - len(shades))
        return bytes(map(shades.__getitem__, across))

    def _words(self, to: To) -> str:
        parts = []
        for row, values in enumerate(self.values):
            for column, value in enumerate(values[: len(self.columns) - 1]):
                if value is not None:
                    red, green, blue = colour_at(self.shades.scale, self.shades.share(value))
                    x, y = to((self.columns[column] + self.columns[column + 1]) / 2, (self.rows[row] + self.rows[row + 1]) / 2)
                    parts.append(draw_text(f"{value:.4g}", x, y, "#000000" if red * 0.3 + green * 0.6 + blue * 0.1 > 128 else "#ffffff", anchor="middle"))
        return "".join(parts)


def _on_page(one: float, other: float, room: float) -> tuple[float, float]:
    """Where what is between them starts on the page, and how much of it is there."""
    start, end = max(min(one, other), 0.0), min(max(one, other), room)
    return start, end - start


def _cell_at(edges: list[float], start: float, length: float) -> list[int]:
    """For each pixel from `start`, the cell it is in."""
    turned = edges[0] > edges[-1]
    ordered = edges[::-1] if turned else edges
    cells, cell = [], 0
    for pixel in range(max(1, round(length))):
        while cell < len(ordered) - 2 and ordered[cell + 1] <= start + pixel + 0.5:
            cell += 1
        cells.append(len(ordered) - 2 - cell if turned else cell)
    return cells


def _png(width: int, lines: list[bytes], palette: bytes) -> bytes:
    """https://www.w3.org/TR/png/: the last colour of the palette is seen through."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, len(lines), 8, 3, 0, 0, 0)
    clear = b"\xff" * _SHADES + b"\0"
    return b"\x89PNG\r\n\x1a\n" + b"".join([
        chunk(b"IHDR", head), chunk(b"PLTE", palette), chunk(b"tRNS", clear), chunk(b"IDAT", zlib.compress(b"".join(b"\0" + line for line in lines), 1)), chunk(b"IEND", b""),
    ])


@dataclass
class Photo:
    corners: tuple[float, float, float, float]
    source: str

    def extent(self) -> Extent:
        x0, y0, x1, y1 = self.corners
        return [x0, x1], [y0, y1]

    def draw(self, to: To) -> str:
        x0, y0, x1, y1 = self.corners
        (a, b), (c, d) = to(x0, y0), to(x1, y1)
        return f'<image x="{min(a, c):.1f}" y="{min(b, d):.1f}" width="{abs(c - a):.1f}" height="{abs(d - b):.1f}" preserveAspectRatio="none" href="{self.source}"/>'


Mark = Line | Dots | Bars | Strokes | Cells | Photo
