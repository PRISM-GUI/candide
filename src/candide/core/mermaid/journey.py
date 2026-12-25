"""journey: the steps of somebody's day, and how each felt, from 0 to 5."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Journey, JourneyStep
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^journey$")
MOST_STEPS, MOST_ACTORS = 200, 8


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, section, steps, actors = "", "", [], set()
    for line, stmt in bare_lines(lines[1:]):
        word, _, rest = stmt.partition(" ")
        if is_aside(stmt):
            continue
        if word == "title":
            title = short_label(rest)
        elif word == "section":
            section = short_label(rest)
        elif step := _step(stmt, section):
            steps.append(step)
            actors.update(step.actors)
            if len(steps) == MOST_STEPS + 1 or len(actors) > MOST_ACTORS:
                b.error(line, f"a journey has at most {MOST_STEPS} steps and {MOST_ACTORS} people")
                break
        else:
            b.error(line, f"cannot read this line: {stmt!r}; a step goes as in Make tea: 5: Me, Cat")
    if not steps and not b.errors:
        b.error(lines[0][0], "nothing to draw: a journey needs steps such as Make tea: 5: Me, Cat")
    b.chart = Journey(title, tuple(steps))


def _step(stmt: str, section: str) -> JourneyStep | None:
    name, *told = (part.strip() for part in stmt.split(":", 2))
    if not name or not told or told[0] not in ("0", "1", "2", "3", "4", "5"):
        return None
    actors = dict.fromkeys(filter(None, map(short_label, (told[1:] or [""])[0].split(","))))
    return JourneyStep(short_label(name), section, int(told[0]), tuple(actors))
