"""A Mermaid chart drawn as an SVG: PRISM's plots have neither names on an axis, a legend nor a picture to save.

A pie is drawn as bars, the largest first: their lengths compare, and small slices keep their names.
The colours were checked for colour blindness, in this order, on both backgrounds."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from candide.core.mermaid import Chart
from candide.core.svg_marks import (
    LINE, LONGEST_NAME, MARGIN, TEXT, WIDTH, Look, draw_box, draw_dot, draw_legend, draw_line, draw_text, draw_title, shortened, svg_page,
)
from candide.core.svg_text import text_width

Labels = list[tuple[float, str]]  # a place along an axis, and what is written there


_HEIGHT = 500.0
_THICKEST = 36.0  # a bar
_TALLEST_ROWS = 3000.0  # of a horizontal chart
_SLANTED, _TURN = 150.0, 40.0  # the longest name written aslant, and its angle
_FEW = 40  # points: each has its dot


def number(value: float) -> str:
    return f"{value:,.0f}" if value == int(value) and abs(value) < 1e12 else f"{value:,.6g}"


def names_of(chart: Chart) -> list[str]:
    """What each place along the x-axis is called: its name, or its number."""
    if chart.names:
        return list(chart.names)
    count = max((len(each.values) for each in chart.series), default=0)
    first, last = chart.x_range or (1, count)
    step = (last - first) / max(count - 1, 1)
    return [number(first + step * at) for at in range(count)]


def _labels(chart: Chart) -> list[tuple[float, str]]:
    """What is written along the x-axis, and at which place: the names, or round numbers."""
    names = names_of(chart)
    if chart.names or len(names) < 2:
        return list(enumerate(names))
    first, last = chart.x_range or (1, len(names))
    step = _round_step((last - first) / 8)
    step = step if chart.x_range else max(step, 1)
    ticks = (step * at for at in range(math.ceil(first / step), math.floor(last / step) + 1))
    return [((tick - first) / (last - first) * (len(names) - 1), number(tick)) for tick in ticks]


def series_names(chart: Chart) -> list[str]:
    """Those without a name are told apart by their kind and their number."""
    counts = {kind: itertools.count(1) for kind in ("bar", "line")}
    numbered = [f"{each.kind.capitalize()} {next(counts[each.kind])}" for each in chart.series]
    return [each.name or numbered[at] for at, each in enumerate(chart.series)]


def summary(chart: Chart) -> str:
    if chart.kind == "pie":
        return "Pie chart, drawn as bars, the largest first"
    return f"Chart of {count(chart)} values"


def count(chart: Chart) -> int:
    return sum(len(each.values) for each in chart.series)


def table(chart: Chart) -> list[list[str]]:
    """A row for each place along the x-axis, under the names of the columns."""
    if chart.kind == "pie":
        values = map(number, chart.series[0].values)
        return [["", "Value", "Share"], *map(list, zip(names_of(chart), values, shares(chart)))]
    columns = itertools.zip_longest(*(map(number, each.values) for each in chart.series), fillvalue="")
    return [["", *series_names(chart)], *([name, *cells] for name, cells in zip(names_of(chart), columns))]


def shares(chart: Chart) -> list[str]:
    """Of each slice of a pie."""
    values = chart.series[0].values
    whole = sum(values)
    return [f"{100 * value / whole:.1f} %" for value in values]


def _at_ends(chart: Chart) -> list[str]:
    """What stands at the end of each bar, when there is one a place."""
    values = [number(value) for value in chart.series[0].values]
    if chart.kind != "pie":
        return values
    return [f"{value} ({share})" for value, share in zip(values, shares(chart))] if chart.shows_values else shares(chart)


@dataclass(frozen=True)
class _Scale:
    low: float
    high: float
    ticks: tuple[float, ...]


def _scale(chart: Chart) -> _Scale:
    """The y-axis: its range as asked, or round numbers around the values; bars start from 0."""
    values = [value for each in chart.series for value in each.values]
    values += [0.0] if any(each.kind == "bar" for each in chart.series) else []
    low, high = chart.y_range or (min(values), max(values))
    if high - low <= 1e-9 * max(abs(low), abs(high), 1e-290):
        high = low + (abs(low) or 1.0)
    step = _round_step((high - low) / 5)
    first, last = (math.ceil, math.floor) if chart.y_range else (math.floor, math.ceil)
    ticks = tuple(step * at for at in range(first(low / step), last(high / step) + 1))
    return _Scale(low, high, ticks) if chart.y_range else _Scale(ticks[0], ticks[-1], ticks)


def _round_step(least: float) -> float:
    power = 10.0 ** math.floor(math.log10(least))
    return next(power * times for times in (1, 2, 2.5, 5, 10, 20) if power * times >= least * 0.999)


@dataclass(frozen=True)
class _Plot:
    """Where a place along the x-axis and a value of the y-axis are, whichever way the chart lies."""

    left: float
    top: float
    width: float
    height: float
    count: int
    scale: _Scale
    horizontal: bool

    @property
    def band(self) -> float:
        return (self.height if self.horizontal else self.width) / max(self.count, 1)

    def along(self, place: float) -> float:
        return (self.top if self.horizontal else self.left) + (place + 0.5) * self.band

    def across(self, value: float) -> float:
        part = (value - self.scale.low) / (self.scale.high - self.scale.low)
        part = min(max(part, -1000.0), 1000.0)  # far outside a range that was asked for
        return self.left + part * self.width if self.horizontal else self.top + (1 - part) * self.height

    def point(self, along: float, across: float) -> tuple[float, float]:
        return (across, along) if self.horizontal else (along, across)


def drawn(chart: Chart, look: Look) -> str:
    top, head = _head(chart, look)
    labels = _labels(chart)
    plot = _pie_plot(chart, top, labels) if chart.kind == "pie" else _xy_plot(chart, top, labels)
    axes = [_labels_beside(plot, labels, look)] if plot.horizontal else [_labels_under(plot, labels, look)]
    if chart.kind != "pie":
        axes = [_grid(plot, look), *axes, _axis_titles(chart, plot, labels, look)]
    height = plot.top + plot.height + _below(chart, plot, labels)
    marks = f'<clipPath id="plot">{draw_box(plot.left - 5, plot.top - 5, plot.width + 10, plot.height + 10)}</clipPath>'
    marks += f'<g clip-path="url(#plot)">{_bars(chart, plot, look)}{_lines(chart, plot, look)}</g>'
    parts = [head, *axes, marks, _said_values(chart, plot, look)]
    return svg_page(height, parts, look)


def _head(chart: Chart, look: Look) -> tuple[float, str]:
    """The title and the legend, and where they end."""
    top, title = draw_title(chart.title, look)
    if len(chart.series) < 2:
        return top + 6, title
    entries = [(name, colour, 10 if each.kind == "bar" else 3) for each, name, colour in zip(chart.series, series_names(chart), look.colours)]
    top, legend = draw_legend(entries, top, look)
    return top + 6, title + legend


def _pie_plot(chart: Chart, top: float, labels: Labels) -> _Plot:
    left = MARGIN + _widest(labels) + 10
    said = max(text_width(end, TEXT) for end in _at_ends(chart))
    most = max(chart.series[0].values)
    return _Plot(left, top, WIDTH - MARGIN - said - 10 - left, 28.0 * len(labels), len(labels), _Scale(0, most, ()), True)


def _xy_plot(chart: Chart, top: float, labels: Labels) -> _Plot:
    scale, count = _scale(chart), len(names_of(chart))
    beside = labels if chart.horizontal else [(tick, number(tick)) for tick in scale.ticks]
    title = chart.x_title if chart.horizontal else chart.y_title
    left = MARGIN + _widest(beside) + 10 + (LINE + 6 if title else 0)
    bars = sum(each.kind == "bar" for each in chart.series)
    rows = min(count * max(14.0 * bars + 12, 28.0), _TALLEST_ROWS)
    height = rows if chart.horizontal else _HEIGHT - 2 * MARGIN - 70

    def plot_from(left: float) -> _Plot:
        return _Plot(left, top + 6, WIDTH - MARGIN - 16 - left, height, count, scale, chart.horizontal)

    plot = plot_from(left)
    if chart.horizontal or _side_by_side(plot, labels):
        return plot
    return plot_from(max(left, _slant(labels)[0]))  # the first name, aslant, starts left of its place


def _below(chart: Chart, plot: _Plot, labels: Labels) -> float:
    if chart.kind == "pie":
        return MARGIN
    under = chart.y_title if chart.horizontal else chart.x_title
    slant = 0 if chart.horizontal or _side_by_side(plot, labels) else _slant(labels)[1]
    return MARGIN + LINE + slant + (LINE + 4 if under else 0)


def _slant(labels: Labels) -> tuple[float, float]:
    """How wide and how high the longest name is, written aslant."""
    long, turn = min(_widest(labels), _SLANTED), math.radians(_TURN)
    return long * math.cos(turn) + 8, long * math.sin(turn)


def _side_by_side(plot: _Plot, labels: Labels) -> bool:
    return _widest(labels) + 8 <= _apart(plot, labels)


def _apart(plot: _Plot, labels: Labels) -> float:
    return (labels[1][0] - labels[0][0]) * plot.band if len(labels) > 1 else WIDTH


def _readable(plot: _Plot, labels: Labels) -> Labels:
    """All of them, or one in a few when their lines would touch."""
    return labels[:: math.ceil(LINE / _apart(plot, labels))]


def _labels_under(plot: _Plot, labels: Labels, look: Look) -> str:
    y = plot.top + plot.height + 14
    if _side_by_side(plot, labels):
        return "".join(draw_text(name, plot.along(place), y, look.soft, anchor="middle") for place, name in labels)
    return "".join(
        draw_text(shortened(name, _SLANTED), plot.along(place) + 4, y - 2, look.soft, anchor="end", turn=-_TURN)
        for place, name in _readable(plot, labels)
    )


def _labels_beside(plot: _Plot, labels: Labels, look: Look) -> str:
    return "".join(
        draw_text(shortened(name, LONGEST_NAME), plot.left - 10, plot.along(place), look.soft, anchor="end")
        for place, name in _readable(plot, labels)
    )


def _grid(plot: _Plot, look: Look) -> str:
    parts = []
    for tick in plot.scale.ticks:
        at = plot.across(tick)
        ends = [plot.point(edge, at) for edge in (plot.along(-0.5), plot.along(plot.count - 0.5))]
        parts.append(draw_line(ends, look.grid, 1))
        if plot.horizontal:
            parts.append(draw_text(number(tick), at, plot.top + plot.height + 14, look.soft, anchor="middle"))
        else:
            parts.append(draw_text(number(tick), plot.left - 10, at, look.soft, anchor="end"))
    return "".join(parts)


def _axis_titles(chart: Chart, plot: _Plot, labels: Labels, look: Look) -> str:
    beside, under = (chart.x_title, chart.y_title) if chart.horizontal else (chart.y_title, chart.x_title)
    parts = []
    if beside:
        middle = plot.top + plot.height / 2
        parts.append(draw_text(shortened(beside, plot.height), MARGIN + 4, middle, look.soft, anchor="middle", turn=-90))
    if under:
        y = plot.top + plot.height + _below(chart, plot, labels) - MARGIN
        parts.append(draw_text(shortened(under, plot.width), plot.left + plot.width / 2, y, look.soft, anchor="middle"))
    return "".join(parts)


def _bars(chart: Chart, plot: _Plot, look: Look) -> str:
    """Those of one place side by side."""
    bars = [(each, colour) for each, colour in zip(chart.series, look.colours) if each.kind == "bar"]
    if not bars:
        return ""
    step = min(plot.band * 0.8 / len(bars), _THICKEST)
    thick = step - min(2, step * 0.2)
    start = min(max(0.0, plot.scale.low), plot.scale.high)
    parts = []
    for order, (each, colour) in enumerate(bars):
        aside = (order - (len(bars) - 1) / 2) * step - thick / 2
        for at, value in enumerate(each.values):
            a, b = sorted((plot.across(start), plot.across(value)))
            along = plot.along(at) + aside
            parts.append(draw_box(a, along, b - a, thick, colour, 2) if plot.horizontal else draw_box(along, a, thick, b - a, colour, 2))
    return "".join(parts)


def _lines(chart: Chart, plot: _Plot, look: Look) -> str:
    parts = []
    for each, colour in zip(chart.series, look.colours):
        if each.kind == "line":
            points = [plot.point(plot.along(at), plot.across(value)) for at, value in enumerate(each.values)]
            parts.append(draw_line(points, colour, 2))
            if len(points) <= _FEW:
                parts += [draw_dot(x, y, 4, colour, look.background) for x, y in points]
    return "".join(parts)


def _said_values(chart: Chart, plot: _Plot, look: Look) -> str:
    """At the end of each bar, when there is one a place and room for them."""
    if len(chart.series) != 1 or chart.series[0].kind != "bar":
        return ""
    values = chart.series[0].values
    said = _at_ends(chart)
    if not plot.horizontal and _widest(list(enumerate(said))) > plot.band or plot.horizontal and plot.band < LINE:
        return ""
    ends = [min(max(value, plot.scale.low), plot.scale.high) for value in values]
    if plot.horizontal:
        placed = [(plot.across(end) + 8, plot.along(at), text) for at, (end, text) in enumerate(zip(ends, said))]
        return "".join(draw_text(text, x, y, look.ink) for x, y, text in placed if x + text_width(text, TEXT) <= WIDTH - 8)
    return "".join(
        draw_text(text, plot.along(at), plot.across(end) + (-10 if value >= 0 else 10), look.ink, anchor="middle")
        for at, (value, end, text) in enumerate(zip(values, ends, said))
    )


def _widest(labels: Labels) -> float:
    return min(max((text_width(name, TEXT) for _place, name in labels), default=0.0), LONGEST_NAME)
