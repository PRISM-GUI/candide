"""A Mermaid sankey drawn as an SVG: the names in columns from left to right, each as tall as what goes through it, and a band
for each flow."""

from __future__ import annotations

import math
from dataclasses import dataclass
from graphlib import TopologicalSorter

from candide.core.mermaid.model import Flow, Sankey
from candide.core.svg_marks import LINE, LONGEST_NAME, MARGIN, WIDTH, Look, draw_box, draw_shape, draw_text, shortened, svg_page

_TALL, _BAR, _GAP = 380.0, 12.0, LINE  # all that flows; a name's bar; between two of them, so that their names have room
_CURVE = [at / 16 for at in range(17)]


@dataclass(frozen=True)
class _Bar:
    x: float
    top: float
    height: float


def summary(sankey: Sankey) -> str:
    return f"Sankey of {count(sankey)} flows between {len(_names(sankey))} names"


def count(sankey: Sankey) -> int:
    return len(sankey.flows)


def table(sankey: Sankey) -> list[list[str]]:
    return [["From", "To", "Value"], *([flow.source, flow.target, _said(flow.value, sankey)] for flow in sankey.flows)]


def _said(value: float, sankey: Sankey) -> str:
    return f"{sankey.prefix}{value:.10g}{sankey.suffix}"


def _names(sankey: Sankey) -> list[str]:
    return list(dict.fromkeys(name for flow in sankey.flows for name in (flow.source, flow.target)))


def drawn(sankey: Sankey, look: Look) -> str:
    names = _names(sankey)
    through = {name: _through(sankey, name) for name in names}
    columns = _ordered(_columns(sankey, names), sankey.flows)
    height = _TALL + _GAP * (max(map(len, columns)) - 1)
    bars = _bars(columns, through, height)
    colours = {name: look.colours[at % len(look.colours)] for at, name in enumerate(names)} | dict(sankey.colours)
    parts = [
        *_gradients(sankey, bars, colours),
        *_bands(sankey, bars, through, colours),
        *(draw_box(bar.x, bar.top, _BAR, max(bar.height, 1), colours[name]) for name, bar in bars.items()),
        *(_name(name, _said(through[name], sankey) if sankey.shows_values else "", bar, (WIDTH - 2 * MARGIN) / len(columns), look) for name, bar in bars.items()),
    ]
    return svg_page(height + 2 * MARGIN, parts, look)


def _through(sankey: Sankey, name: str) -> float:
    return max(math.fsum(f.value for f in sankey.flows if f.source == name), math.fsum(f.value for f in sankey.flows if f.target == name))


def _columns(sankey: Sankey, names: list[str]) -> list[list[str]]:
    """Each name after all that flows into it, those with a choice where the text aligns them."""
    after, before = ({name: set() for name in names} for _ in range(2))
    for flow in sankey.flows:
        after[flow.source].add(flow.target)
        before[flow.target].add(flow.source)
    first = _furthest(before)
    last = max(first.values())
    if sankey.alignment == "right":
        at = {name: last - steps for name, steps in _furthest(after).items()}
    elif sankey.alignment == "center":  # what nothing flows into is just before what it flows into
        at = {name: column if before[name] else min(first[target] for target in after[name]) - 1 for name, column in first.items()}
    else:
        at = {name: column if after[name] or sankey.alignment == "left" else last for name, column in first.items()}
    columns = [[name for name in names if at[name] == column] for column in range(last + 1)]
    return [column for column in columns if column]


def _furthest(linked: dict[str, set[str]]) -> dict[str, int]:
    """How many flows there are at most from each name on, those of `linked` being next to it."""
    steps: dict[str, int] = {}
    for name in TopologicalSorter(linked).static_order():
        steps[name] = max((steps[other] + 1 for other in linked[name]), default=0)
    return steps


def _ordered(columns: list[list[str]], flows: tuple[Flow, ...]) -> list[list[str]]:
    """Each name about as high as the names it takes from, for fewer crossings."""
    places: dict[str, float] = {}
    ordered = []
    for column in columns:
        column = sorted(column, key=lambda name: _mean_place(name, flows, places))
        places |= {name: (at + 0.5) / len(column) for at, name in enumerate(column)}
        ordered.append(column)
    return ordered


def _mean_place(name: str, flows: tuple[Flow, ...], places: dict[str, float]) -> float:
    came = [(places[flow.source], flow.value) for flow in flows if flow.target == name]
    total = math.fsum(value for _place, value in came)
    return math.fsum(place * value for place, value in came) / total if total else 0.5


def _bars(columns: list[list[str]], through: dict[str, float], height: float) -> dict[str, _Bar]:
    scale = _TALL / max(math.fsum(through[name] for name in column) for column in columns)
    step = (WIDTH - 2 * MARGIN - _BAR) / max(len(columns) - 1, 1)
    bars = {}
    for at, column in enumerate(columns):
        used = scale * math.fsum(through[name] for name in column)
        gap = (height - used) / (len(column) + 1)
        top = MARGIN + gap if len(column) == 1 else MARGIN
        gap = gap if len(column) == 1 else (height - used) / (len(column) - 1)
        for name in column:
            bars[name] = _Bar(MARGIN + step * at, top, scale * through[name])
            top += bars[name].height + gap
    return bars


def _gradients(sankey: Sankey, bars: dict[str, _Bar], colours: dict[str, str]) -> list[str]:
    if sankey.coloured_as != "gradient":
        return []
    return [_gradient(at, bars[flow.source].x + _BAR, bars[flow.target].x, colours[flow.source], colours[flow.target]) for at, flow in enumerate(sankey.flows)]


def _gradient(at: int, left: float, right: float, first: str, last: str) -> str:
    stops = f'<stop offset="0" stop-color="{first}"/><stop offset="1" stop-color="{last}"/>'
    return f'<linearGradient id="flow{at}" gradientUnits="userSpaceOnUse" x1="{left:.1f}" y1="0" x2="{right:.1f}" y2="0">{stops}</linearGradient>'


def _colour(sankey: Sankey, at: int, colours: dict[str, str]) -> str:
    flow = sankey.flows[at]
    return {"source": colours[flow.source], "target": colours[flow.target], "gradient": f"url(#flow{at})"}.get(sankey.coloured_as, sankey.coloured_as)


def _bands(sankey: Sankey, bars: dict[str, _Bar], through: dict[str, float], colours: dict[str, str]) -> list[str]:
    flows = sankey.flows
    left, right = {name: bar.top for name, bar in bars.items()}, {name: bar.top for name, bar in bars.items()}
    thick = [flow.value / through[flow.source] * bars[flow.source].height if through[flow.source] else 0.0 for flow in flows]
    leaving, entering = {}, {}
    for at in sorted(range(len(flows)), key=lambda at: bars[flows[at].target].top):
        leaving[at] = right[flows[at].source]
        right[flows[at].source] += thick[at]
    for at in sorted(range(len(flows)), key=lambda at: bars[flows[at].source].top):
        entering[at] = left[flows[at].target]
        left[flows[at].target] += thick[at]
    return [
        _band((bars[flow.source].x + _BAR, leaving[at]), (bars[flow.target].x, entering[at]), thick[at], _colour(sankey, at, colours))
        for at, flow in enumerate(flows)
    ]


def _band(start: tuple[float, float], end: tuple[float, float], thick: float, colour: str) -> str:
    (x1, y1), (x2, y2) = start, end
    above = [(x1 + (x2 - x1) * at, y1 + (y2 - y1) * at * at * (3 - 2 * at)) for at in _CURVE]
    return draw_shape([*above, *((x, y + max(thick, 1)) for x, y in reversed(above))], colour, opacity=0.4)


def _name(name: str, value: str, bar: _Bar, room: float, look: Look) -> str:
    """With what goes through it: on the right of its bar, or on the left in the last column."""
    is_last = bar.x > WIDTH - MARGIN - 2 * _BAR
    text = f"{shortened(name, max(min(room - 80, LONGEST_NAME), 30))} {value}".strip()
    return draw_text(text, bar.x - 6 if is_last else bar.x + _BAR + 6, bar.top + bar.height / 2, look.ink, anchor="end" if is_last else "start")
