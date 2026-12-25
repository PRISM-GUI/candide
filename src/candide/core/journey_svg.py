"""A Mermaid journey drawn as an SVG: a row a step, how it felt as a bar, and who was there."""

from __future__ import annotations

from candide.core.mermaid.model import Journey
from candide.core.svg_marks import MARGIN, TEXT, WIDTH, Look, draw_box, draw_dot, draw_legend, draw_text, draw_title, svg_page
from candide.core.svg_rows import draw_names, rows_of

_BEST = 5
_WORDS = ("0", "1, bad", "2", "3", "4", "5, good")
_COLOURS = (7, 7, 1, 3, 2, 5)  # of each score, from red to green


def summary(journey: Journey) -> str:
    return f"Journey of {count(journey)} steps"


def count(journey: Journey) -> int:
    return len(journey.steps)


def table(journey: Journey) -> list[list[str]]:
    return [["", "Score", "Who", "Section"], *([s.name, f"{s.score} of {_BEST}", ", ".join(s.actors), s.section] for s in journey.steps)]


def drawn(journey: Journey, look: Look) -> str:
    top, title = draw_title(journey.title, look)
    actors = list(dict.fromkeys(actor for step in journey.steps for actor in step.actors))
    colours = dict(zip(actors, look.colours))
    legend = ""
    if actors:
        top, legend = draw_legend([(actor, colour, 10) for actor, colour in colours.items()], top, look)
    names = [step.name for step in journey.steps]
    rows = rows_of(names, [step.section for step in journey.steps], top + 6)
    dots = 18 * len(actors)
    room = WIDTH - MARGIN - dots - 70 - rows.left
    parts = [title, legend, *draw_names(rows, names, look)]
    for step, y in zip(journey.steps, rows.middles):
        height, length = rows.row * 0.5, max(room * step.score / _BEST, 2)
        parts.append(draw_box(rows.left, y - height / 2, room, height, look.grid, 3))
        parts.append(draw_box(rows.left, y - height / 2, length, height, look.colours[_COLOURS[step.score]], 3))
        parts.append(draw_text(_WORDS[step.score], rows.left + room + 8, y, look.ink))
        parts += [
            draw_dot(WIDTH - MARGIN - dots + 18 * at + 9, y, TEXT * 0.4, colours[actor], look.background)
            for at, actor in enumerate(actors) if actor in step.actors
        ]
    return svg_page(rows.bottom + MARGIN, parts, look)
