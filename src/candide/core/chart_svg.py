"""A Mermaid chart drawn as an SVG: PRISM's plots have neither names on an axis, a legend nor a picture to save.

A pie is drawn as bars, the largest first: their lengths compare, and small slices keep their names.
The colours were checked for colour blindness, in this order, on both backgrounds."""

from __future__ import annotations

import html
import itertools
import math
from dataclasses import dataclass

from candide.core.mermaid import Chart, Series
from candide.core.svg_text import text_width


Labels = list[tuple[float, str]]  # a place along an axis, and what is written there


@dataclass(frozen=True)
class _Look:
    background: str
    ink: str
    soft: str
    grid: str
    colours: tuple[str, ...]


# PRISM's own background and text, and a colour for each of the most series a chart may have.
_DARK = _Look(
    "#0e1016", "#e8ebf8", "#98a0c4", "#2a2f3d",
    ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
)
_LIGHT = _Look(
    "#f5f4f0", "#1a1d30", "#565c7a", "#dcdbd6",
    ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
)
_WIDTH, _HEIGHT, _MARGIN = 900.0, 500.0, 20.0
_TITLE, _TEXT = 17.0, 13.0  # sizes of letters
_LINE = 18.0  # of text, its height
_THICKEST = 36.0  # a bar
_TALLEST_ROWS = 3000.0  # of a horizontal chart
_LONGEST_NAME = 230.0
_SLANTED, _TURN = 150.0, 40.0  # the longest name written aslant, and its angle
_FEW = 40  # points: each has its dot


@dataclass(frozen=True)
class ChartPicture:
    """What the menu that saves a diagram asks of one."""

    chart: Chart

    def cards(self) -> tuple[Series, ...]:
        return self.chart.series

    def svg(self, *, light: bool = False) -> str:
        return _drawn(self.chart, _LIGHT if light else _DARK)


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


def _drawn(chart: Chart, look: _Look) -> str:
    top, head = _head(chart, look)
    labels = _labels(chart)
    plot = _pie_plot(chart, top, labels) if chart.kind == "pie" else _xy_plot(chart, top, labels)
    axes = [_labels_beside(plot, labels, look)] if plot.horizontal else [_labels_under(plot, labels, look)]
    if chart.kind != "pie":
        axes = [_grid(plot, look), *axes, _axis_titles(chart, plot, labels, look)]
    height = plot.top + plot.height + _below(chart, plot, labels)
    marks = f'<clipPath id="plot">{_box(plot.left - 5, plot.top - 5, plot.width + 10, plot.height + 10)}</clipPath>'
    marks += f'<g clip-path="url(#plot)">{_bars(chart, plot, look)}{_lines(chart, plot, look)}</g>'
    parts = [_box(0, 0, _WIDTH, height, look.background), head, *axes, marks, _said_values(chart, plot, look)]
    size = f'width="{_WIDTH:g}" height="{height:.0f}" viewBox="0 0 {_WIDTH:g} {height:.0f}"'
    return f'<svg xmlns="http://www.w3.org/2000/svg" {size}>\n' + "\n".join(parts) + "\n</svg>\n"


def _head(chart: Chart, look: _Look) -> tuple[float, str]:
    """The title and the legend, and where they end."""
    top, parts = _MARGIN, []
    if chart.title:
        parts.append(_text(_shortened(chart.title, _WIDTH - 2 * _MARGIN, _TITLE), _MARGIN, top + 10, look.ink, size=_TITLE, bold=True))
        top += 34
    if len(chart.series) > 1:
        x = _MARGIN
        for each, name, colour in zip(chart.series, series_names(chart), look.colours):
            name = _shortened(name, _LONGEST_NAME)
            if x > _MARGIN and x + 20 + text_width(name, _TEXT) > _WIDTH - _MARGIN:
                x, top = _MARGIN, top + _LINE
            thick = 10 if each.kind == "bar" else 3
            parts += [_box(x, top + 8 - thick / 2, 14, thick, colour), _text(name, x + 20, top + 8, look.soft)]
            x += 20 + text_width(name, _TEXT) + 22
        top += _LINE + 10
    return top + 6, "".join(parts)


def _pie_plot(chart: Chart, top: float, labels: Labels) -> _Plot:
    left = _MARGIN + _widest(labels) + 10
    said = max(text_width(end, _TEXT) for end in _at_ends(chart))
    most = max(chart.series[0].values)
    return _Plot(left, top, _WIDTH - _MARGIN - said - 10 - left, 28.0 * len(labels), len(labels), _Scale(0, most, ()), True)


def _xy_plot(chart: Chart, top: float, labels: Labels) -> _Plot:
    scale, count = _scale(chart), len(names_of(chart))
    beside = labels if chart.horizontal else [(tick, number(tick)) for tick in scale.ticks]
    title = chart.x_title if chart.horizontal else chart.y_title
    left = _MARGIN + _widest(beside) + 10 + (_LINE + 6 if title else 0)
    bars = sum(each.kind == "bar" for each in chart.series)
    rows = min(count * max(14.0 * bars + 12, 28.0), _TALLEST_ROWS)
    height = rows if chart.horizontal else _HEIGHT - 2 * _MARGIN - 70

    def plot_from(left: float) -> _Plot:
        return _Plot(left, top + 6, _WIDTH - _MARGIN - 16 - left, height, count, scale, chart.horizontal)

    plot = plot_from(left)
    if chart.horizontal or _side_by_side(plot, labels):
        return plot
    return plot_from(max(left, _slant(labels)[0]))  # the first name, aslant, starts left of its place


def _below(chart: Chart, plot: _Plot, labels: Labels) -> float:
    if chart.kind == "pie":
        return _MARGIN
    under = chart.y_title if chart.horizontal else chart.x_title
    slant = 0 if chart.horizontal or _side_by_side(plot, labels) else _slant(labels)[1]
    return _MARGIN + _LINE + slant + (_LINE + 4 if under else 0)


def _slant(labels: Labels) -> tuple[float, float]:
    """How wide and how high the longest name is, written aslant."""
    long, turn = min(_widest(labels), _SLANTED), math.radians(_TURN)
    return long * math.cos(turn) + 8, long * math.sin(turn)


def _side_by_side(plot: _Plot, labels: Labels) -> bool:
    return _widest(labels) + 8 <= _apart(plot, labels)


def _apart(plot: _Plot, labels: Labels) -> float:
    return (labels[1][0] - labels[0][0]) * plot.band if len(labels) > 1 else _WIDTH


def _readable(plot: _Plot, labels: Labels) -> Labels:
    """All of them, or one in a few when their lines would touch."""
    return labels[:: math.ceil(_LINE / _apart(plot, labels))]


def _labels_under(plot: _Plot, labels: Labels, look: _Look) -> str:
    y = plot.top + plot.height + 14
    if _side_by_side(plot, labels):
        return "".join(_text(name, plot.along(place), y, look.soft, anchor="middle") for place, name in labels)
    return "".join(
        _text(_shortened(name, _SLANTED), plot.along(place) + 4, y - 2, look.soft, anchor="end", turn=-_TURN)
        for place, name in _readable(plot, labels)
    )


def _labels_beside(plot: _Plot, labels: Labels, look: _Look) -> str:
    return "".join(
        _text(_shortened(name, _LONGEST_NAME), plot.left - 10, plot.along(place), look.soft, anchor="end")
        for place, name in _readable(plot, labels)
    )


def _grid(plot: _Plot, look: _Look) -> str:
    parts = []
    for tick in plot.scale.ticks:
        at = plot.across(tick)
        ends = [plot.point(edge, at) for edge in (plot.along(-0.5), plot.along(plot.count - 0.5))]
        parts.append(_line(ends, look.grid, 1))
        if plot.horizontal:
            parts.append(_text(number(tick), at, plot.top + plot.height + 14, look.soft, anchor="middle"))
        else:
            parts.append(_text(number(tick), plot.left - 10, at, look.soft, anchor="end"))
    return "".join(parts)


def _axis_titles(chart: Chart, plot: _Plot, labels: Labels, look: _Look) -> str:
    beside, under = (chart.x_title, chart.y_title) if chart.horizontal else (chart.y_title, chart.x_title)
    parts = []
    if beside:
        middle = plot.top + plot.height / 2
        parts.append(_text(_shortened(beside, plot.height), _MARGIN + 4, middle, look.soft, anchor="middle", turn=-90))
    if under:
        y = plot.top + plot.height + _below(chart, plot, labels) - _MARGIN
        parts.append(_text(_shortened(under, plot.width), plot.left + plot.width / 2, y, look.soft, anchor="middle"))
    return "".join(parts)


def _bars(chart: Chart, plot: _Plot, look: _Look) -> str:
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
            parts.append(_box(a, along, b - a, thick, colour, 2) if plot.horizontal else _box(along, a, thick, b - a, colour, 2))
    return "".join(parts)


def _lines(chart: Chart, plot: _Plot, look: _Look) -> str:
    parts = []
    for each, colour in zip(chart.series, look.colours):
        if each.kind == "line":
            points = [plot.point(plot.along(at), plot.across(value)) for at, value in enumerate(each.values)]
            parts.append(_line(points, colour, 2))
            if len(points) <= _FEW:
                parts += [f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{colour}" stroke="{look.background}" stroke-width="2"/>' for x, y in points]
    return "".join(parts)


def _said_values(chart: Chart, plot: _Plot, look: _Look) -> str:
    """At the end of each bar, when there is one a place and room for them."""
    if len(chart.series) != 1 or chart.series[0].kind != "bar":
        return ""
    values = chart.series[0].values
    said = _at_ends(chart)
    if not plot.horizontal and _widest(list(enumerate(said))) > plot.band or plot.horizontal and plot.band < _LINE:
        return ""
    ends = [min(max(value, plot.scale.low), plot.scale.high) for value in values]
    if plot.horizontal:
        placed = [(plot.across(end) + 8, plot.along(at), text) for at, (end, text) in enumerate(zip(ends, said))]
        return "".join(_text(text, x, y, look.ink) for x, y, text in placed if x + text_width(text, _TEXT) <= _WIDTH - 8)
    return "".join(
        _text(text, plot.along(at), plot.across(end) + (-10 if value >= 0 else 10), look.ink, anchor="middle")
        for at, (value, end, text) in enumerate(zip(values, ends, said))
    )


def _widest(labels: Labels) -> float:
    return min(max((text_width(name, _TEXT) for _place, name in labels), default=0.0), _LONGEST_NAME)


def _shortened(text: str, room: float, size: float = _TEXT) -> str:
    if text_width(text, size, bold=size == _TITLE) <= room:
        return text
    widths = itertools.accumulate(text_width(letter, size, bold=size == _TITLE) for letter in text)
    fitting = sum(width <= room - size for width in widths)
    return text[:fitting].rstrip() + "…"


def _text(text: str, x: float, y: float, colour: str, *, size: float = _TEXT, bold: bool = False, anchor: str = "start", turn: float = 0) -> str:
    """Centred on the height `y`; `svg_text.steady` then says its baseline and its width."""
    looks = ' font-weight="bold"' if bold else ""
    looks += f' transform="rotate({turn:g} {x:.1f} {y:.1f})"' if turn else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="Noto Sans, sans-serif" font-size="{size:g}" fill="{colour}" '
        f'text-anchor="{anchor}" dominant-baseline="central"{looks}>{html.escape(text)}</text>'
    )


def _box(x: float, y: float, width: float, height: float, colour: str = "", round: float = 0) -> str:
    looks = (f' fill="{colour}"' if colour else "") + (f' rx="{min(round, width / 2, height / 2):.1f}"' if round else "")
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}"{looks}/>'


def _line(points: list[tuple[float, float]], colour: str, width: float) -> str:
    places = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return f'<polyline points="{places}" fill="none" stroke="{colour}" stroke-width="{width:g}" stroke-linejoin="round"/>'
