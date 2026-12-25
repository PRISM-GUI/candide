"""Rows under one another, their names on the left, in sections: a gantt's tasks, the steps of a journey."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from candide.core.svg_marks import LONGEST_NAME, MARGIN, WIDTH, Look, draw_line, draw_text, shortened, widest

_TALLEST, _LOWEST, _HEIGHT = 3000.0, 16.0, 28.0  # all the rows; one of many; one of a few


@dataclass(frozen=True)
class Rows:
    left: float  # where the names end
    middles: tuple[float, ...]  # the height of each row's middle
    headings: tuple[tuple[str, float], ...]  # the sections' names, and their heights
    bottom: float
    row: float  # its height


def rows_of(names: Sequence[str], sections: Sequence[str], top: float) -> Rows:
    starts = [section and section != before for before, section in zip(["", *sections], sections)]
    row = max(_LOWEST, min(_HEIGHT, _TALLEST / max(len(names) + sum(map(bool, starts)), 1)))
    middles, headings = [], []
    for section, starts_here in zip(sections, starts):
        if starts_here:
            headings.append((section, top + row / 2))
            top += row
        middles.append(top + row / 2)
        top += row
    return Rows(MARGIN + widest(names) + 14, tuple(middles), tuple(headings), top, row)


def draw_names(rows: Rows, names: Sequence[str], look: Look) -> list[str]:
    lines = [draw_line([(MARGIN, y - rows.row / 2), (WIDTH - MARGIN, y - rows.row / 2)], look.grid, 1) for _section, y in rows.headings]
    sections = [draw_text(shortened(section, WIDTH - 2 * MARGIN), MARGIN, y, look.ink, bold=True) for section, y in rows.headings]
    return [*lines, *sections, *(draw_text(shortened(name, LONGEST_NAME), MARGIN, y, look.soft) for name, y in zip(names, rows.middles))]
