"""What each trace of a Plotly figure becomes between its axes: https://plotly.com/python/reference/."""

from __future__ import annotations

import base64
import itertools
import math
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.chart_svg import round_step
from candide.core.plotly_figure import Axis, Numbers, colour_of, part, values_of, words_of
from candide.core.plotly_marks import Bars, Cells, Dots, Line, Mark, Photo, Place, Shades, Strokes

_MOST_PIXELS = 50_000_000  # of a picture in a figure
_PICTURE = re.compile(r"data:image/png;base64,[A-Za-z0-9+/=]+")
LOG_BAR_BOTTOM = -300.0  # where a bar of a log axis starts: below all that is seen


@dataclass
class Trace:
    """With its colour, and the axes it is on."""

    said: dict
    colour: str
    x: Axis
    y: Axis
    shades: Shades | None = None

    @property
    def kind(self) -> str:
        return str(self.said.get("type") or "scatter")

    @property
    def lies(self) -> bool:
        """Its bars go from left to right."""
        asked = self.said.get("orientation")
        values = {"histogram": "x", "box": "y"}.get(self.kind)  # the column that has them when it stands
        return asked == "h" if asked in ("h", "v") else values is not None and values not in self.said

    @property
    def opacity(self) -> float:
        given = [part(self.said, "marker").get("opacity"), self.said.get("opacity")]
        return math.prod(value for value in given if isinstance(value, (int, float)))

    def columns(self) -> tuple[list, list]:
        x, y = values_of(self.said.get("x")), values_of(self.said.get("y"))
        count = max(len(x), len(y))
        return x or _counted(self.said, "x", count), y or _counted(self.said, "y", count)


def _counted(said: dict, name: str, count: int) -> list:
    """A column that is not given: 0, 1, 2..."""
    start, step = said.get(f"{name}0", 0), said.get(f"d{name}", 1)
    start = start if isinstance(start, (int, float)) else 0
    return [start + step * at for at in range(count)]


# Lines and dots


def of_scatters(traces: list[Trace]) -> list[Mark]:
    marks: list[Mark] = []
    stacks = _stacks(traces)
    before: list[Place] = []
    for trace in traces:
        x, y = trace.columns()
        xs, ys = trace.x.measure(x), trace.y.measure(y)
        group = trace.said.get("stackgroup")
        if group:
            xs, ys = _on_top(xs, ys, stacks[str(group)])
        points = list(zip(xs, ys))
        whole = [point for point in points if None not in point]
        marks += _error_bars(trace, points)
        mode = str(trace.said.get("mode") or ("lines" if len(points) >= 20 or group else "lines+markers"))
        line = part(trace.said, "line")
        fill = trace.said.get("fill") or ("tonexty" if group else "none")
        if ("lines" in mode or fill != "none") and whole:
            colour = colour_of(line.get("color"), trace.colour)
            width = float(line.get("width", 2)) if "lines" in mode else 0
            under = _under(fill, whole, before, trace.y)
            marks.append(Line(points, colour, width, str(line.get("dash")), under, colour_of(trace.said.get("fillcolor"), colour)))
        if "markers" in mode and whole:
            marks.append(_dots(trace, points))
        before = whole
    return marks


def _stacks(traces: list[Trace]) -> dict[str, dict[float, float]]:
    """By their names: every place one of its traces has, with nothing on it yet."""
    places: dict[str, set[float]] = {}
    for trace in traces:
        if group := trace.said.get("stackgroup"):
            places.setdefault(str(group), set()).update(x for x in trace.x.measure(trace.columns()[0]) if x is not None)
    return {group: dict.fromkeys(sorted(all_of), 0.0) for group, all_of in places.items()}


def _on_top(xs: Numbers, ys: Numbers, so_far: dict[float, float]) -> tuple[Numbers, Numbers]:
    """At every place of the stack, a value that is not there counting for nothing, as Plotly has it."""
    for x, y in zip(xs, ys):
        if x is not None:
            so_far[x] += y or 0.0
    return list(so_far), list(so_far.values())


def _under(fill: str, points: list[Place], before: list[Place], axis: Axis) -> list[Place]:
    if fill == "tonexty" and before:
        return before[::-1]
    if fill in ("tozeroy", "tonexty"):
        ground = min(y for _x, y in points) if axis.kind == "log" else 0.0
        return [(points[-1][0], ground), (points[0][0], ground)]
    return []


def _dots(trace: Trace, points: list) -> Dots:
    marker = part(trace.said, "marker")
    colours, sizes = marker.get("color"), marker.get("size")
    given = values_of(colours)
    if given and trace.shades is not None:
        shown: list[str] = [trace.shades.colour(value) for value in _numbers(given)]
    else:
        shown = [colour_of(each, trace.colour) for each in given] or [colour_of(colours, trace.colour)]
    radii = _radii(marker, _numbers(values_of(sizes))) or [float(sizes) / 2 if isinstance(sizes, (int, float)) else 3.0]
    kept = [(point, colour, radius) for point, colour, radius in zip(points, itertools.cycle(shown), itertools.cycle(radii)) if None not in point]
    opacity = trace.opacity * (0.7 if len(radii) > 1 and "opacity" not in marker else 1)
    return Dots([point for point, _c, _r in kept], [colour for _p, colour, _r in kept], [radius for _p, _c, radius in kept], opacity)


def _radii(marker: dict, sizes: Numbers) -> list[float]:
    """As Plotly counts them: `sizeref` for each pixel, of the surface or of the width."""
    each, least = float(marker.get("sizeref") or 1), float(marker.get("sizemin") or 0)
    by_area = marker.get("sizemode") == "area"
    halves = [max(size or 0.0, 0.0) / 2 / each for size in sizes]
    return [min(max(math.sqrt(half) if by_area else half, least), 200.0) for half in halves]


def _numbers(values: list) -> Numbers:
    return Axis({}, "linear").measure(values)


def _error_bars(trace: Trace, points: list) -> list[Mark]:
    marks = []
    for name, axis in (("error_x", trace.x), ("error_y", trace.y)):
        error = part(trace.said, name)
        if not error or error.get("visible") is False or axis.kind not in ("linear", "log"):
            continue
        ends = []
        for point, (less, more) in zip(points, _reaches(error, points, name == "error_x")):
            if None in point or less is None or more is None:
                continue
            across = name == "error_x"
            middle = point[0] if across else point[1]
            value = 10**middle if axis.kind == "log" else middle
            low, high = axis.measure([value - less, value + more])
            low, high = middle if low is None else low, middle if high is None else high
            ends.append(((low, point[1]), (high, point[1])) if across else ((point[0], low), (point[0], high)))
        marks.append(Strokes(ends, colour_of(error.get("color"), trace.colour), 1.2))
    return marks


def _reaches(error: dict, points: list, across: bool) -> list[tuple[float | None, float | None]]:
    kind = error.get("type") or ("data" if "array" in error else "percent")
    if kind == "data":
        more = _numbers(values_of(error.get("array")))
        less = _numbers(values_of(error.get("arrayminus"))) or more
        return list(zip(less, more))
    if kind == "constant":
        return [(float(error.get("value", 0)),) * 2] * len(points)
    share = float(error.get("value", 10)) / 100
    return [(None, None) if None in point else (abs(point[0 if across else 1]) * share,) * 2 for point in points]


# Bars and histograms


@dataclass
class _Heap:
    """The bars of one trace: where each stands, and how long it is."""

    trace: Trace
    places: Numbers
    lengths: Numbers
    ground: Numbers


def of_bars(traces: list[Trace], layout: dict) -> list[Mark]:
    heaps = _counted_bars([trace for trace in traces if trace.kind == "histogram"]) + [_given_bars(trace) for trace in traces if trace.kind == "bar"]
    places = sorted({place for heap in heaps for place in heap.places if place is not None})
    apart = min((b - a for a, b in zip(places, places[1:]) if b - a > 1e-9 * abs(b)), default=1.0)
    counts = any(heap.trace.kind == "histogram" and _along(heap.trace).kind != "category" for heap in heaps)
    room = apart * (1 - float(layout.get("bargap", 0 if counts else 0.2)))
    mode = layout.get("barmode") or "group"
    beside = len(heaps) if mode == "group" else 1
    so_far: dict[tuple[float, bool], float] = {}
    marks: list[Mark] = []
    for order, heap in enumerate(heaps):
        thick = room / beside
        aside = (order - (beside - 1) / 2) * thick if beside > 1 else 0.0
        boxes = []
        for place, length, ground in zip(heap.places, heap.lengths, heap.ground):
            if place is None or length is None:
                boxes.append((0.0, 0.0, 0.0, 0.0))
                continue
            start = so_far.get((place, length < 0), 0.0) if mode in ("stack", "relative") else ground or 0.0
            so_far[place, length < 0] = start + length
            boxes.append(_box(heap.trace, place + aside, thick / 2, start, start + length))
        kept = [(box, colour) for box, colour, place in zip(boxes, itertools.cycle(_bar_colours(heap.trace)), heap.places) if place is not None]
        marks.append(Bars([box for box, _colour in kept], [colour for _box_, colour in kept], heap.trace.opacity))
    return marks


def _box(trace: Trace, middle: float, half: float, start: float, end: float) -> tuple[float, float, float, float]:
    if _across(trace).kind == "log":  # its bars start below all that is seen
        start, end = LOG_BAR_BOTTOM if start <= 0 else math.log10(start), math.log10(end) if end > 0 else LOG_BAR_BOTTOM
    return (start, middle - half, end, middle + half) if trace.lies else (middle - half, start, middle + half, end)


def _along(trace: Trace) -> Axis:
    return trace.y if trace.lies else trace.x


def _across(trace: Trace) -> Axis:
    return trace.x if trace.lies else trace.y


def _bar_colours(trace: Trace) -> list[str]:
    given = part(trace.said, "marker").get("color")
    if (each := values_of(given)) and trace.shades is not None:
        return [trace.shades.colour(value) for value in _numbers(each)]
    return [colour_of(one, trace.colour) for one in each] or [colour_of(given, trace.colour)]


def _given_bars(trace: Trace) -> _Heap:
    x, y = trace.columns()
    places, lengths = (y, x) if trace.lies else (x, y)
    base = trace.said.get("base")
    ground = _numbers(values_of(base)) or [float(base) if isinstance(base, (int, float)) else 0.0] * len(places)
    return _Heap(trace, _along(trace).measure(places), _numbers(lengths), ground)


def _counted_bars(traces: list[Trace]) -> list[_Heap]:
    """Those of histograms: all with the same steps."""
    seen = [(trace, _along(trace).measure(_counted_values(trace))) for trace in traces]
    everything = [value for _trace, values in seen for value in values if value is not None]
    if not everything:
        return []
    start, step, count = _steps(traces, everything)
    heaps = []
    for trace, values in seen:
        sums = [0.0] * count
        weights = _numbers(values_of(trace.said.get("x" if trace.lies else "y"))) if trace.said.get("histfunc") == "sum" else []
        for value, weight in zip(values, weights or itertools.repeat(1.0)):
            if value is not None and 0 <= (at := math.floor((value - start) / step + 1e-9)) < count:
                sums[at] += weight or 0.0
        places: Numbers = [start + (at + 0.5) * step for at in range(count)]
        heaps.append(_Heap(trace, places, _normal(sums, step, str(trace.said.get("histnorm") or "")), [0.0] * count))
    return heaps


def _counted_values(trace: Trace) -> list:
    return values_of(trace.said.get("y" if trace.lies else "x"))


def _steps(traces: list[Trace], values: list[float]) -> tuple[float, float, int]:
    """Where the first bar starts, how wide each is, and how many."""
    axis, low, high = _along(traces[0]), min(values), max(values)
    if axis.kind == "category":
        return -0.5, 1.0, round(high) + 1
    asked = next((part(trace.said, "ybins" if trace.lies else "xbins") for trace in traces), {})
    if isinstance(size := asked.get("size"), (int, float)) and size > 0:
        start = axis.measure([asked.get("start")])[0]
        step = size / 1000 if axis.kind == "date" else float(size)
        start = low if start is None else start
    else:
        counted = "nbinsy" if traces[0].lies else "nbinsx"
        most = next((int(trace.said[counted]) for trace in traces if trace.said.get(counted)), 0)
        most = most or min(max(math.ceil(2 * len(values) ** (1 / 3)), 5), 60)
        step = round_step((high - low) / most) if high > low else 1.0
        start = math.floor(low / step) * step
    return start, step, min(math.floor((high - start) / step + 1e-9) + 1, 5000)


def _normal(sums: list[float], step: float, how: str) -> list[float]:
    whole = sum(sums) or 1.0
    times = {"percent": 100 / whole, "probability": 1 / whole, "density": 1 / step, "probability density": 1 / whole / step}.get(how, 1.0)
    return [value * times for value in sums]


# Boxes that sum up many values


def of_boxes(traces: list[Trace], layout: dict) -> list[Mark]:
    beside = list(dict.fromkeys(str(trace.said.get("offsetgroup", at)) for at, trace in enumerate(traces))) if layout.get("boxmode") == "group" else [""]
    marks: list[Mark] = []
    for at, trace in enumerate(traces):
        order = beside.index(str(trace.said.get("offsetgroup", at))) if len(beside) > 1 else 0
        half = 0.35 / len(beside)
        aside = (order - (len(beside) - 1) / 2) * 2.2 * half
        for place, values in sorted(_groups(trace).items()):
            marks += _summed_up(trace, place + aside, half, sorted(values))
    return marks


def names_of_boxes(trace: Trace) -> list:
    """What each of its values stands over: names that are given, or its own."""
    lies = trace.lies
    count = len(values_of(trace.said.get("x" if lies else "y")))
    return values_of(trace.said.get("y" if lies else "x")) or [words_of(trace.said.get("name")) or " "] * count


def _groups(trace: Trace) -> dict[float, list[float]]:
    groups: dict[float, list[float]] = {}
    places = _along(trace).measure(names_of_boxes(trace))
    for place, value in zip(places, _across(trace).measure(values_of(trace.said.get("x" if trace.lies else "y")))):
        if place is not None and value is not None:
            groups.setdefault(place, []).append(value)
    return groups


def _summed_up(trace: Trace, place: float, half: float, values: list[float]) -> list[Mark]:
    first, middle, third = (_quartile(values, share) for share in (0.25, 0.5, 0.75))
    reach = 1.5 * (third - first)
    inside = [value for value in values if first - reach <= value <= third + reach]
    turn: Callable[[float, float], Place] = (lambda along, across: (across, along)) if trace.lies else (lambda along, across: (along, across))
    colour = colour_of(part(trace.said, "marker").get("color"), trace.colour)
    box = (*turn(place - half, first), *turn(place + half, third))
    arms = [(turn(place, first), turn(place, inside[0])), (turn(place, third), turn(place, inside[-1]))]
    ends = [(turn(place - half / 2, end), turn(place + half / 2, end)) for end in (inside[0], inside[-1])]
    beyond = [turn(place, value) for value in values if not first - reach <= value <= third + reach]
    edges = [(turn(place + side * half, first), turn(place + side * half, third)) for side in (-1, 1)]
    edges += [(turn(place - half, end), turn(place + half, end)) for end in (first, third)]
    return [
        Bars([box], [colour], 0.35), Strokes([*arms, *ends, *edges], colour), Strokes([(turn(place - half, middle), turn(place + half, middle))], colour, 2.5),
        *([Dots(beyond, [colour], [2.5], 1.0)] if beyond and trace.said.get("boxpoints") is not False else []),
    ]


def _quartile(values: list[float], share: float) -> float:
    """As Plotly does: the tenth way of https://jse.amstat.org/v14n3/langford.html."""
    at = min(max(len(values) * share - 0.5, 0.0), len(values) - 1.0)
    below = math.floor(at)
    above = min(below + 1, len(values) - 1)
    return values[below] + (values[above] - values[below]) * (at - below)


# Tables of numbers, and pictures


def of_cells(trace: Trace) -> Cells:
    rows = [_numbers(values_of(row)) for row in values_of(trace.said.get("z"))]
    wide = max(map(len, rows))
    x, y = trace.columns()
    edges = _edges(trace.x, x if trace.said.get("x") else _counted(trace.said, "x", wide), wide), _edges(trace.y, y if trace.said.get("y") else _counted(trace.said, "y", len(rows)), len(rows))
    assert trace.shades is not None
    said = "z" in str(trace.said.get("texttemplate") or "") and wide * len(rows) <= 400
    return Cells(*edges, rows, trace.shades, said)


def _edges(axis: Axis, places: list, count: int) -> list[float]:
    """Halfway between the middles of the cells; or as given, when there is one more than the cells."""
    at = axis.measure(places)
    if None in at or len(at) not in (count, count + 1):
        raise ValueError("a cell without a place")
    if len(at) == count + 1:
        return at
    if len(at) == 1:
        return [at[0] - 0.5, at[0] + 0.5]
    between = [(a + b) / 2 for a, b in zip(at, at[1:])]
    return [2 * at[0] - between[0], *between, 2 * at[-1] - between[-1]]


def of_picture(trace: Trace) -> Photo:
    source = trace.said.get("source")
    if not isinstance(source, str) or not _PICTURE.fullmatch(source):
        raise ValueError("a picture that is not in the figure")
    data = base64.b64decode(source.partition(",")[2])
    if not data.startswith(b"\x89PNG") or len(data) < 24:
        raise ValueError("a picture whose size is not known")
    width, height = struct.unpack(">II", data[16:24])
    if width * height > _MOST_PIXELS:
        raise ValueError("it has too many pixels")
    x0, y0, dx, dy = (float(trace.said.get(name, other)) for name, other in (("x0", 0), ("y0", 0), ("dx", 1), ("dy", 1)))
    return Photo((x0 - dx / 2, y0 - dy / 2, x0 + (width - 0.5) * dx, y0 + (height - 0.5) * dy), source)
