"""A Mermaid packet drawn as an SVG: 32 bits a row; a field that goes on is drawn on each of its rows."""

from __future__ import annotations

from candide.core.mermaid.model import Bits, Packet
from candide.core.svg_marks import MARGIN, WIDTH, Look, draw_box, draw_text, draw_title, shortened, svg_page

_BITS = 32  # a row
_BIT, _BOX, _ROW = (WIDTH - 2 * MARGIN) / _BITS, 30.0, 50.0


def summary(packet: Packet) -> str:
    return f"Packet of {packet.fields[-1].last + 1} bits in {count(packet)} fields"


def count(packet: Packet) -> int:
    return len(packet.fields)


def table(packet: Packet) -> list[list[str]]:
    return [["", "Bits", "Length"], *([field.name, _span(field), str(field.last - field.first + 1)] for field in packet.fields)]


def _span(field: Bits) -> str:
    return f"{field.first}-{field.last}" if field.last > field.first else str(field.first)


def drawn(packet: Packet, look: Look) -> str:
    top, title = draw_title(packet.title, look)
    rows = packet.fields[-1].last // _BITS + 1
    return svg_page(top + rows * _ROW + MARGIN / 2, [title, *(_field(field, top, look) for field in packet.fields)], look)


def _field(field: Bits, top: float, look: Look) -> str:
    parts = []
    for row in range(field.first // _BITS, field.last // _BITS + 1):
        first, last = max(field.first, row * _BITS), min(field.last, row * _BITS + _BITS - 1)
        x, y, width = MARGIN + first % _BITS * _BIT, top + row * _ROW, (last - first + 1) * _BIT
        parts += [draw_box(x + 1, y + 16, width - 2, _BOX, look.grid, 3), _name(field, x, y + 16 + _BOX / 2, width, look)]
        numbers = [(first, x + 3, "start"), (last, x + width - 3, "end")] if last > first else [(first, x + width / 2, "middle")]
        parts += [draw_text(str(bit), at, y + 8, look.soft, size=10, anchor=anchor) for bit, at, anchor in numbers]
    return "".join(parts)


def _name(field: Bits, x: float, y: float, width: float, look: Look) -> str:
    """Its first letters in a field of one bit."""
    return draw_text(shortened(field.name, width - 4), x + width / 2, y, look.ink, anchor="middle")
