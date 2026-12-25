"""What Candide's own drawings are made of, as SVG: the colours of each background, and texts, boxes and lines."""

from __future__ import annotations

import html
import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.svg_text import text_width


@dataclass(frozen=True)
class Look:
    background: str
    ink: str
    soft: str
    grid: str
    colours: tuple[str, ...]


# PRISM's own background and text, and a colour for each of the most series a chart may have.
DARK = Look(
    "#0e1016", "#e8ebf8", "#98a0c4", "#2a2f3d",
    ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
)
LIGHT = Look(
    "#f5f4f0", "#1a1d30", "#565c7a", "#dcdbd6",
    ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
)
WIDTH, MARGIN = 900.0, 20.0  # of every drawing
TITLE, TEXT = 17.0, 13.0  # sizes of letters
LINE = 18.0  # of text, its height
LONGEST_NAME = 230.0  # beside a row, or in a legend
_HEAD = 9.0  # of an arrow


def svg_page(height: float, parts: list[str], look: Look) -> str:
    size = f'width="{WIDTH:g}" height="{height:.0f}" viewBox="0 0 {WIDTH:g} {height:.0f}"'
    drawn = [draw_box(0, 0, WIDTH, height, look.background), *parts]
    return f'<svg xmlns="http://www.w3.org/2000/svg" {size}>\n' + "\n".join(drawn) + "\n</svg>\n"


def draw_title(title: str, look: Look) -> tuple[float, str]:
    """Where it ends, and itself."""
    if not title:
        return MARGIN, ""
    return MARGIN + 34, draw_text(shortened(title, WIDTH - 2 * MARGIN, TITLE), MARGIN, MARGIN + 10, look.ink, size=TITLE, bold=True)


def draw_legend(entries: list[tuple[str, str, float]], top: float, look: Look) -> tuple[float, str]:
    """A name, a colour and how thick its mark is, for each. Where it ends, and itself."""
    x, parts = MARGIN, []
    for name, colour, thick in entries:
        name = shortened(name, LONGEST_NAME)
        if x > MARGIN and x + 20 + text_width(name, TEXT) > WIDTH - MARGIN:
            x, top = MARGIN, top + LINE
        parts += [draw_box(x, top + 8 - thick / 2, 14, thick, colour), draw_text(name, x + 20, top + 8, look.soft)]
        x += 20 + text_width(name, TEXT) + 22
    return top + LINE + 10, "".join(parts)


def shortened(text: str, room: float, size: float = TEXT) -> str:
    if text_width(text, size, bold=size == TITLE) <= room:
        return text
    widths = itertools.accumulate(text_width(letter, size, bold=size == TITLE) for letter in text)
    fitting = sum(width <= room - size for width in widths)
    return text[:fitting].rstrip() + "…"


def draw_text(text: str, x: float, y: float, colour: str, *, size: float = TEXT, bold: bool = False, anchor: str = "start", turn: float = 0) -> str:
    """Centred on the height `y`; `svg_text.steady` then says its baseline and its width."""
    looks = ' font-weight="bold"' if bold else ""
    looks += f' transform="rotate({turn:g} {x:.1f} {y:.1f})"' if turn else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Noto Sans, sans-serif" font-size="{size:g}" fill="{colour}" '
        f'text-anchor="{anchor}" dominant-baseline="central"{looks}>{html.escape(text)}</text>'
    )


def draw_box(x: float, y: float, width: float, height: float, colour: str = "", round: float = 0, edge: str = "") -> str:
    looks = (f' fill="{colour}"' if colour else "") + (f' stroke="{edge}" stroke-width="2"' if edge else "") + (f' rx="{min(round, width / 2, height / 2):.1f}"' if round else "")
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}"{looks}/>'


def draw_line(points: list[tuple[float, float]], colour: str, width: float, *, dashed: bool = False) -> str:
    places, dashes = _places(points), ' stroke-dasharray="6 4"' if dashed else ""
    return f'<polyline points="{places}" fill="none" stroke="{colour}" stroke-width="{width:g}" stroke-linejoin="round"{dashes}/>'


def draw_shape(corners: list[tuple[float, float]], colour: str, *, opacity: float = 1) -> str:
    looks = f' fill-opacity="{opacity:g}"' if opacity < 1 else ""
    return f'<polygon points="{_places(corners)}" fill="{colour}"{looks}/>'


def _places(points: list[tuple[float, float]]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in points)


def draw_dot(x: float, y: float, radius: float, colour: str, edge: str) -> str:
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius:g}" fill="{colour}" stroke="{edge}" stroke-width="2"/>'


def draw_diamond(x: float, y: float, radius: float, colour: str, edge: str) -> str:
    corners = f"{x:.1f},{y - radius:.1f} {x + radius:.1f},{y:.1f} {x:.1f},{y + radius:.1f} {x - radius:.1f},{y:.1f}"
    return f'<polygon points="{corners}" fill="{colour}" stroke="{edge}" stroke-width="2"/>'


def draw_head(start: tuple[float, float], end: tuple[float, float], colour: str) -> str:
    """The point of an arrow that ends at `end`."""
    turn = math.atan2(end[1] - start[1], end[0] - start[0])
    back = [(end[0] - _HEAD * math.cos(turn + side), end[1] - _HEAD * math.sin(turn + side)) for side in (0.45, -0.45)]
    return draw_shape([end, *back], colour)


def widest(names: Iterable[str], most: float = LONGEST_NAME) -> float:
    return min(max((text_width(name, TEXT) for name in names), default=0.0), most)


def wrapped(text: str, room: float, most_lines: int) -> list[str]:
    """Its words on lines no wider than `room`; the last one is shortened when there are more."""
    lines: list[str] = []
    for word in text.split():
        if lines and text_width(longer := f"{lines[-1]} {word}", TEXT) <= room:
            lines[-1] = longer
        else:
            lines.append(word)
    kept = lines[: most_lines - 1] + ([" ".join(lines[most_lines - 1 :])] if len(lines) >= most_lines else [])
    return [shortened(line, room) for line in kept]
