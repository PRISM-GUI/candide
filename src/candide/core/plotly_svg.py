"""A Plotly figure drawn as an SVG, for where there is no browser: its axes, its legend, what is said on it. Neither its colours of a dark
page nor what follows the pointer."""

from __future__ import annotations

import binascii
import dataclasses
import itertools
import json
import math
from dataclasses import dataclass

from candide.core import chart_svg
from candide.core.axis_ticks import Ticks, linear_ticks
from candide.core.mermaid.model import Chart, Series
from candide.core.plotly_figure import COLOURS, Axis, colour_of, part, scale_of, template_of, values_of, words_of
from candide.core.plotly_marks import HIGHEST, Bars, Cells, Line, Mark, Photo, Shades
from candide.core.plotly_traces import LOG_BAR_BOTTOM, Trace, names_of_boxes, of_bars, of_boxes, of_cells, of_picture, of_scatters
from candide.core.svg_marks import (
    LIGHT, LINE, LONGEST_NAME, MARGIN, TEXT, WIDTH, Look, draw_box, draw_legend, draw_line, draw_text, draw_title, shortened, svg_page, widest,
)

_LINES, _BARS, _CELLS = ("scatter", "scattergl"), ("bar", "histogram"), ("heatmap", "heatmapgl", "contour")
KINDS = (*_LINES, *_BARS, *_CELLS, "box", "image", "pie")
_WHITE = dataclasses.replace(LIGHT, background="#ffffff")  # as Plotly and Matplotlib have it
_HEIGHT = 480.0
_LEAST = 240.0
_SLANTED, _TURN = 150.0, 40.0  # the longest name written aslant, and its angle
_BESIDE = 80.0  # the bar that says what the colours mean
_MOST_WORDS = 200  # shapes, and as many notes


def drawn(text: str, look: Look = _WHITE) -> str:
    """ValueError for a figure that is not as Plotly writes one, or of a kind that is not drawn."""
    try:
        return _figure(json.loads(text), look)
    except (TypeError, KeyError, IndexError, AttributeError, ArithmeticError, OSError, RecursionError, binascii.Error) as error:
        raise ValueError(f"the figure could not be read: {error!r}") from error


def not_drawn(figure: dict) -> list[str]:
    """The kinds of its traces that are not drawn."""
    kinds = {str(trace.get("type") or "scatter") for trace in _traces(figure)}
    return sorted(kinds - set(KINDS)) or (["pie"] if "pie" in kinds and len(_traces(figure)) > 1 else [])


def about(figure: dict) -> str:
    """Its title, its axes and what is on it, in a line."""
    layout = part(figure, "layout")
    traces = _traces(figure)
    names = [f"{trace.get('type') or 'scatter'} {words_of(trace.get('name'))}".strip() for trace in traces[:8]]
    names += [f"{len(traces) - 8} more"] if len(traces) > 8 else []
    axes = [f"{name}: {title}" for name in ("x", "y") if (title := words_of(part(layout, f"{name}axis").get("title")))]
    return "; ".join(["Plotly figure", *filter(None, [words_of(layout.get("title"))]), *axes, ", ".join(names)])


def _traces(figure: dict) -> list[dict]:
    data = figure.get("data")
    return [trace for trace in data if isinstance(trace, dict) and trace.get("visible") in (None, True)] if isinstance(data, list) else []


@dataclass
class _Pane:
    """What is between one axis of each side."""

    names: tuple[str, str]
    x: Axis
    y: Axis
    marks: list[Mark]
    left: float = 0
    top: float = 0
    width: float = 0
    height: float = 0

    def to(self, x: float, y: float) -> tuple[float, float]:
        return self.left + self.x.share(x) * self.width, self.top + (1 - self.y.share(y)) * self.height


def _figure(figure: dict, look: Look) -> str:
    if unknown := not_drawn(figure):
        raise ValueError(f"not drawn: {', '.join(unknown)}")
    layout, given = part(figure, "layout"), _traces(figure)
    if given and given[0].get("type") == "pie":
        return chart_svg.drawn(_pie(given[0], layout), look)
    axes = _Axes(layout)
    colours = layout.get("colorway") or template_of(layout).get("colorway") or COLOURS
    traces = [_trace(said, colour_of(colours[at % len(colours)], COLOURS[0]), axes, layout) for at, said in enumerate(given)]
    for trace in traces:
        _show_to_axes(trace)
    panes = _panes(traces, axes, layout)
    if not panes:
        raise ValueError("nothing is on it")
    _settle(panes, axes)
    return _page(panes, traces, axes, layout, look)


def _pie(trace: dict, layout: dict) -> Chart:
    shares: dict[str, float] = {}
    values = [float(value or 0) for value in values_of(trace.get("values"))]
    names = [words_of(name) for name in values_of(trace.get("labels"))] or [str(at) for at in range(len(values))]
    for name, value in zip(names, values or itertools.repeat(1.0)):
        shares[name] = shares.get(name, 0.0) + value
    ordered = sorted(shares.items(), key=lambda each: -each[1])
    series = (Series("bar", "", tuple(value for _name, value in ordered)),)
    return Chart(kind="pie", title=words_of(layout.get("title")), names=tuple(name for name, _value in ordered), series=series)


class _Axes:
    """The axes by their short names, as "x2"."""

    def __init__(self, layout: dict):
        self._layout = layout
        self.by_name: dict[str, Axis] = {}

    def __getitem__(self, name: str) -> Axis:
        if name not in self.by_name:
            long = f"{name[0]}axis{name[1:]}"
            own = template_of(self._layout, f"{name[0]}axis")
            self.by_name[name] = Axis({**own, **part(self._layout, long)})
        return self.by_name[name]

    def span(self, name: str) -> tuple[float, float]:
        over = self[name].said.get("overlaying")
        return (self[over] if over in self.by_name else self[name]).span


def _trace(said: dict, colour: str, axes: _Axes, layout: dict) -> Trace:
    marker, line = part(said, "marker"), part(said, "line")
    if not isinstance(marker.get("color"), (dict, list)):
        colour = colour_of(marker.get("color"), colour_of(line.get("color"), colour))
    trace = Trace(said, colour, axes[str(said.get("xaxis") or "x")], axes[str(said.get("yaxis") or "y")])
    if trace.kind in _CELLS:
        trace.shades = _shades(said, [value for row in values_of(said.get("z")) for value in values_of(row)], layout, "z")
    elif (numbers := values_of(marker.get("color"))) and not any(isinstance(value, str) for value in numbers):
        trace.shades = _shades(marker, numbers, layout, "c")
    return trace


def _shades(owner: dict, values: list, layout: dict, letter: str) -> Shades:
    shared = part(layout, str(owner["coloraxis"])) if owner.get("coloraxis") else {}
    said = shared or owner
    letter = "c" if shared else letter
    known = [value for value in values if isinstance(value, (int, float)) and math.isfinite(value)] or [0.0]
    low, high = (said.get(f"{letter}{end}") for end in ("min", "max"))
    scale = scale_of(said.get("colorscale") or template_of(layout, "colorscale").get("sequential"))
    if said.get("reversescale"):
        scale = [(1 - at, colour) for at, colour in reversed(scale)]
    title = words_of(part(said, "colorbar").get("title"))
    return Shades(scale, float(min(known) if low is None else low), float(max(known) if high is None else high), title)


def _show_to_axes(trace: Trace) -> None:
    along, across = (trace.y, trace.x) if trace.lies else (trace.x, trace.y)
    values = "x" if trace.lies else "y"
    if trace.kind == "histogram":
        along.see(values_of(trace.said.get("y" if trace.lies else "x")))
        across.see([])
    elif trace.kind == "box":
        along.see(names_of_boxes(trace))
        across.see(values_of(trace.said.get(values)))
    else:
        if trace.kind == "image":
            trace.y.said.setdefault("autorange", "reversed")  # its first row is on top
        x, y = trace.columns()
        trace.x.see(x)
        trace.y.see(y)


def _panes(traces: list[Trace], axes: _Axes, layout: dict) -> list[_Pane]:
    layout = {**{name: template_of(layout)[name] for name in ("barmode", "boxmode", "bargap") if name in template_of(layout)}, **layout}
    panes = []
    pairs = dict.fromkeys((str(trace.said.get("xaxis") or "x"), str(trace.said.get("yaxis") or "y")) for trace in traces)
    for names in pairs:
        x, y = axes[names[0]], axes[names[1]]
        own = [trace for trace in traces if trace.x is x and trace.y is y]
        of = lambda *kinds: [trace for trace in own if trace.kind in kinds]
        marks: list[Mark] = [*map(of_picture, of("image")), *map(of_cells, of(*_CELLS))]
        marks += [*of_bars(of(*_BARS), layout), *of_boxes(of("box"), layout), *of_scatters(of(*_LINES))]
        panes.append(_Pane(names, x, y, marks))
    return panes


# How far the axes go


def _settle(panes: list[_Pane], axes: _Axes) -> None:
    for side in ("x", "y"):
        together: dict[str, list[str]] = {}
        for name, axis in axes.by_name.items():
            if name[0] == side:
                together.setdefault(_leader(name, axes), []).append(name)
        for names in together.values():
            low, high = _reach([pane for pane in panes if pane.names[side == "y"] in names], side, axes[names[0]])
            for name in names:
                axes[name].settle(low, high)


def _leader(name: str, axes: _Axes) -> str:
    """Of the axes that move as one."""
    for _step in range(20):
        other = axes[name].said.get("matches")
        if other not in axes.by_name or other == name:
            break
        name = other
    return name


def _reach(panes: list[_Pane], side: str, axis: Axis) -> tuple[float, float]:
    """From the least to the most of what is on it, with some room around dots and above bars."""
    if axis.kind == "category":
        return -0.5, max(len(axis.names), 1) - 0.5
    marks = [mark for pane in panes for mark in pane.marks]
    values = [value for mark in marks for value in mark.extent()[side == "y"] if axis.kind != "log" or value > LOG_BAR_BOTTOM]
    low, high = (min(values), max(values)) if values else (0.0, 1.0)
    tight = (Cells, Photo, Line) if side == "x" else (Cells, Photo)
    room = 0.0 if all(isinstance(mark, tight) for mark in marks) else 0.05 * (high - low)
    from_ground = any(isinstance(mark, Bars) for mark in marks) and axis.kind == "linear"
    return low - (0 if from_ground and low == 0 else room), high + (0 if from_ground and high == 0 else room)


# Where all is


def _page(panes: list[_Pane], traces: list[Trace], axes: _Axes, layout: dict, look: Look) -> str:
    top, head = _head(traces, layout, look)
    notes = [note for note in _said_list(layout, "annotations") if note.get("visible") is not False]
    top += LINE if any(note.get("yref") == "paper" and _is_from(note.get("y"), 1) for note in notes) else 0
    height = _height(layout)
    shades = list({(shade.title, shade.low, shade.high): shade for trace in traces if (shade := _bar_wanted(trace, layout)) is not None}.values())[:2]
    left = max((_beside(pane, axes) for pane in panes if pane.x.span[0] < 0.05 and not _on_right(pane)), default=0)
    right = max((_beside(pane, axes) for pane in panes if _on_right(pane)), default=0) + _BESIDE * len(shades)
    under = max(_under(pane, WIDTH - left - right) for pane in panes)
    area = MARGIN + left, top, WIDTH - 2 * MARGIN - left - right - 8, height - top - under - MARGIN
    for pane in panes:
        _put(pane, axes, area)
    parts = [head, *(_drawn_pane(pane, at, axes, look) for at, pane in enumerate(panes)), _shapes(panes, area, layout, look), _notes(panes, area, notes, look)]
    parts += [_shade_bar(shade, WIDTH - MARGIN - _BESIDE * (len(shades) - at) + 14, area, at, look) for at, shade in enumerate(shades)]
    return svg_page(height, parts, look)


def _height(layout: dict) -> float:
    high, wide = layout.get("height"), layout.get("width")
    if not isinstance(high, (int, float)):
        return _HEIGHT
    return min(max(high * (WIDTH / wide if isinstance(wide, (int, float)) and wide > 0 else 1.0), _LEAST), HIGHEST)


def _is_from(value: object, least: float) -> bool:
    return isinstance(value, (int, float)) and value >= least


def _head(traces: list[Trace], layout: dict, look: Look) -> tuple[float, str]:
    top, title = draw_title(words_of(layout.get("title")), look)
    entries: dict[str, tuple[str, str, float]] = {}
    for at, trace in enumerate(traces):
        if trace.said.get("showlegend") is not False and trace.kind not in (*_CELLS, "image"):
            name = words_of(trace.said.get("name")) or f"trace {at}"
            entries.setdefault(str(trace.said.get("legendgroup") or name), (name, trace.colour, 3 if trace.kind in _LINES and "lines" in str(trace.said.get("mode") or "lines") else 10))
    wanted = layout.get("showlegend")
    if wanted is False or not entries or (wanted is None and len(traces) < 2 and not traces[0].said.get("showlegend")):
        return top + 8, title
    top, legend = draw_legend(list(entries.values())[:40], top, look)
    return top, title + legend


def _on_right(pane: _Pane) -> bool:
    return pane.y.said.get("side") == "right"


def _title(axis: Axis) -> str:
    return words_of(axis.said.get("title"))


def _is_shown(axis: Axis) -> bool:
    return axis.said.get("visible") is not False and axis.said.get("showticklabels") is not False


def _beside(pane: _Pane, axes: _Axes) -> float:
    """The room for what is written at the side of it."""
    low, high = axes.span(pane.names[1])
    labels = [text for _place, text in _y_ticks(pane, (high - low) * _HEIGHT)] if _is_shown(pane.y) else []
    return widest(labels) + 12 + (LINE + 4 if _title(pane.y) else 0)


def _y_ticks(pane: _Pane, height: float) -> Ticks:
    return pane.y.ticks(max(round(height / 60), 2))


def _x_ticks(pane: _Pane, width: float) -> Ticks:
    return pane.x.ticks(max(round(width / 95), 2))


def _is_aslant(labels: Ticks, width: float) -> bool:
    return len(labels) > 1 and widest(text for _place, text in labels) + 8 > width / len(labels)


def _under(pane: _Pane, room: float) -> float:
    width = (pane.x.span[1] - pane.x.span[0]) * room
    labels = _x_ticks(pane, width) if _is_shown(pane.x) else []
    slant = min(widest(text for _place, text in labels), _SLANTED) * math.sin(math.radians(_TURN)) if _is_aslant(labels, width) else 0
    return LINE + slant + (LINE + 4 if _title(pane.x) else 0)


def _put(pane: _Pane, axes: _Axes, area: tuple[float, float, float, float]) -> None:
    left, top, width, height = area
    (x0, x1), (y0, y1) = axes.span(pane.names[0]), axes.span(pane.names[1])
    pane.left, pane.width = left + x0 * width, max((x1 - x0) * width, 1)
    pane.top, pane.height = top + (1 - y1) * height, max((y1 - y0) * height, 1)
    if pane.x.said.get("scaleanchor") or pane.y.said.get("scaleanchor") or any(isinstance(mark, Photo) for mark in pane.marks):
        _make_square(pane)


def _make_square(pane: _Pane) -> None:
    """One is as long across as it is up."""
    units = [abs(axis.ends[1] - axis.ends[0]) for axis in (pane.x, pane.y)]
    one = min(pane.width / units[0], pane.height / units[1])
    width, height = max(one * units[0], 1), max(one * units[1], 1)
    pane.left, pane.top = pane.left + (pane.width - width) / 2, pane.top + (pane.height - height) / 2
    pane.width, pane.height = width, height


# What is drawn


def _drawn_pane(pane: _Pane, at: int, axes: _Axes, look: Look) -> str:
    parts = []
    if not pane.y.said.get("overlaying"):
        parts.append(draw_box(pane.left, pane.top, pane.width, pane.height, look.background))
        parts.append(_x_axis(pane, look))
    parts.append(_y_axis(pane, axes, look))
    clip = f'<clipPath id="pane{at}">{draw_box(pane.left, pane.top, pane.width, pane.height)}</clipPath>'
    return "".join([*parts, clip, f'<g clip-path="url(#pane{at})">', *(mark.draw(pane.to) for mark in pane.marks), "</g>"])


def _x_axis(pane: _Pane, look: Look) -> str:
    labels, bottom = _x_ticks(pane, pane.width), pane.top + pane.height
    parts = [draw_line([(x, pane.top), (x, bottom)], look.grid, 1) for x in (pane.to(place, 0)[0] for place, _text in labels)]
    under = 8.0
    if _is_shown(pane.x):
        if _is_aslant(labels, pane.width):
            parts += [draw_text(shortened(text, _SLANTED), pane.to(place, 0)[0] + 4, bottom + 12, look.soft, anchor="end", turn=-_TURN) for place, text in labels]
        else:
            parts += [draw_text(text, pane.to(place, 0)[0], bottom + 14, look.soft, anchor="middle") for place, text in labels]
        under = _under(pane, pane.width / max(pane.x.span[1] - pane.x.span[0], 0.01)) - (LINE + 4 if _title(pane.x) else 0)
    if title := _title(pane.x):
        parts.append(draw_text(shortened(title, pane.width), pane.left + pane.width / 2, bottom + under + 14, look.soft, anchor="middle"))
    return "".join(parts)


def _y_axis(pane: _Pane, axes: _Axes, look: Look) -> str:
    labels, right = _y_ticks(pane, pane.height), pane.left + pane.width
    heights = [pane.to(0, place)[1] for place, _text in labels]
    parts = [] if pane.y.said.get("overlaying") else [draw_line([(pane.left, y), (right, y)], look.grid, 1) for y in heights]
    side, anchor = (right + 8, "start") if _on_right(pane) else (pane.left - 8, "end")
    if _is_shown(pane.y):
        parts += [draw_text(shortened(text, LONGEST_NAME), side, y, look.soft, anchor=anchor) for y, (_place, text) in zip(heights, labels)]
    if title := _title(pane.y):
        away = _beside(pane, axes) - LINE / 2
        parts.append(draw_text(shortened(title, pane.height), right + away if _on_right(pane) else pane.left - away, pane.top + pane.height / 2, look.soft, anchor="middle", turn=-90))
    return "".join(parts)


def _bar_wanted(trace: Trace, layout: dict) -> Shades | None:
    owner = trace.said if trace.kind in _CELLS else part(trace.said, "marker")
    shared = part(layout, str(owner["coloraxis"])) if owner.get("coloraxis") else {}
    default = trace.kind in _CELLS or bool(shared)
    return trace.shades if (shared or owner).get("showscale", default) else None


def _shade_bar(shades: Shades, left: float, area: tuple[float, float, float, float], at: int, look: Look) -> str:
    _left, top, _width, height = area
    stops = "".join(f'<stop offset="{share:g}" stop-color="rgb({red},{green},{blue})"/>' for share, (red, green, blue) in shades.scale)
    parts = [f'<linearGradient id="shades{at}" x1="0" y1="1" x2="0" y2="0">{stops}</linearGradient>', draw_box(left, top, 14, height, f"url(#shades{at})")]
    if shades.high > shades.low:
        ticks = linear_ticks(shades.low, shades.high, max(round(height / 60), 2))
        parts += [draw_text(shortened(text, _BESIDE - 40), left + 20, top + (1 - shades.share(value)) * height, look.soft) for value, text in ticks]
    if shades.title:
        parts.append(draw_text(shortened(shades.title, _BESIDE), left, top - 10, look.soft))
    return "".join(parts)


# What is written and drawn over it


def _said_list(layout: dict, name: str) -> list[dict]:
    return [each for each in values_of(layout.get(name)) if isinstance(each, dict)][:_MOST_WORDS]


def _place(panes: list[_Pane], area: tuple[float, float, float, float], refs: tuple[object, object], x: object, y: object) -> tuple[float, float] | None:
    """Of a point whose sides are each said along an axis ("x2"), a part of that axis ("x2 domain"), or of the whole figure ("paper")."""
    names = [str(ref or name) for ref, name in zip(refs, ("x", "y"))]
    found = []
    for side, (name, value) in enumerate(zip(names, (x, y))):
        start, length = (area[0], area[2]) if side == 0 else (area[1], area[3])
        if name != "paper":
            pane = next((pane for pane in panes if pane.names[side] == name.partition(" ")[0]), None)
            if pane is None:
                return None
            start, length = (pane.left, pane.width) if side == 0 else (pane.top, pane.height)
        if name == "paper" or name.endswith(" domain"):
            share = float(value)  # type: ignore[arg-type]
        else:
            axis = pane.y if side else pane.x
            place = axis.measure([value])[0]
            if place is None:
                return None
            share = axis.share(place)
        found.append(start + (1 - share if side else share) * length)
    return found[0], found[1]


def _shapes(panes: list[_Pane], area: tuple[float, float, float, float], layout: dict, look: Look) -> str:
    parts = []
    for shape in _said_list(layout, "shapes"):
        refs = shape.get("xref"), shape.get("yref")
        start, end = (_place(panes, area, refs, shape.get(f"x{at}"), shape.get(f"y{at}")) for at in (0, 1))
        if start is None or end is None:
            continue
        line = part(shape, "line")
        colour, width = colour_of(line.get("color"), look.ink), min(float(line.get("width", 2)), 20.0)
        if shape.get("type") == "line":
            parts.append(draw_line([start, end], colour, width, dashed=line.get("dash", "solid") != "solid"))
        elif shape.get("type") in (None, "rect"):
            box = min(start[0], end[0]), min(start[1], end[1]), abs(end[0] - start[0]), abs(end[1] - start[1])
            fill = colour_of(shape.get("fillcolor"), "none")
            parts.append(f'<g opacity="{float(shape.get("opacity", 1)):g}">{draw_box(*box, fill, edge=colour if width else "")}</g>')
    return "".join(parts)


def _notes(panes: list[_Pane], area: tuple[float, float, float, float], notes: list[dict], look: Look) -> str:
    parts = []
    anchors = {"left": "start", "right": "end"}
    for note in notes:
        place = _place(panes, area, (note.get("xref"), note.get("yref")), note.get("x"), note.get("y"))
        words = shortened(words_of(note.get("text")), WIDTH / 2)
        if place is None or not words:
            continue
        x, y = place
        colour = colour_of(part(note, "font").get("color"), look.ink)
        if note.get("showarrow") is not False:
            end = x + float(note.get("ax") or 0), y + float(-30 if note.get("ay") is None else note["ay"])
            parts.append(draw_line([(x, y), end], colour, 1))
            x, y = end[0], end[1] - LINE / 2
        else:
            y += {"bottom": -LINE / 2, "top": LINE / 2}.get(str(note.get("yanchor")), 0.0)
        turn = float(note.get("textangle") or 0)
        parts.append(draw_text(words, x, y, colour, size=TEXT, anchor=anchors.get(str(note.get("xanchor")), "middle"), turn=turn if turn % 360 else 0))
    return "".join(parts)
