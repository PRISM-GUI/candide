"""A Mermaid kanban drawn as an SVG."""

from __future__ import annotations

from candide.core.mermaid.model import Card, Column, Kanban
from candide.core.svg_marks import LINE, MARGIN, WIDTH, Look, draw_box, draw_text, shortened, svg_page, wrapped

_GAP, _PAD, _MOST_LINES = 10.0, 8.0, 6


def summary(board: Kanban) -> str:
    return f"Board of {count(board)} cards in {len(board.columns)} columns"


def count(board: Kanban) -> int:
    return sum(len(column.cards) for column in board.columns)


def table(board: Kanban) -> list[list[str]]:
    cards = [(card, column) for column in board.columns for card in column.cards]
    return [["", "Column", "Notes"], *([card.title, column.title, ", ".join(card.notes)] for card, column in cards)]


def drawn(board: Kanban, look: Look) -> str:
    width = (WIDTH - 2 * MARGIN + _GAP) / len(board.columns) - _GAP
    columns = [_column(column, MARGIN + at * (width + _GAP), width, look) for at, column in enumerate(board.columns)]
    return svg_page(max(bottom for bottom, _drawn in columns) + MARGIN, [drawn for _bottom, drawn in columns], look)


def _column(column: Column, x: float, width: float, look: Look) -> tuple[float, str]:
    """Where it ends, and itself."""
    title = f"{shortened(column.title, width - 50)} ({len(column.cards)})"
    y, parts = MARGIN + LINE + _GAP, [draw_text(title, x + 2, MARGIN + LINE / 2, look.ink, bold=True)]
    for card in column.cards:
        lines = _lines(card, width - 2 * _PAD, look)
        height = LINE * len(lines) + 2 * _PAD
        parts.append(draw_box(x, y, width, height, look.grid, 5))
        parts += [draw_text(said, x + _PAD, y + _PAD + LINE * (at + 0.5), colour) for at, (said, colour) in enumerate(lines)]
        y += height + _GAP
    return y, "".join(parts)


def _lines(card: Card, room: float, look: Look) -> list[tuple[str, str]]:
    notes = " · ".join(card.notes)
    return [(line, look.ink) for line in wrapped(card.title, room, _MOST_LINES)] + ([(shortened(notes, room), look.soft)] if notes else [])
