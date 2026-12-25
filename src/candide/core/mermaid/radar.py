"""radar: a value on each of several axes around a middle, for one curve or more."""

import re

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.charts import number_in
from candide.core.mermaid.model import Radar, Series
from candide.core.mermaid.settings import title_above
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^radar(?:-beta)?\s*:?$")
MOST_AXES, MOST_CURVES, MOST_TICKS = 40, 8, 20
_LONGEST_CURVE = 60  # lines it may run over
_LABEL = r"""(?:\[(?P<label>"[^"]*+"|'[^']*+'|[^\]"']*+)\])?+"""
_AXIS = re.compile(rf"\s*+(?P<id>[\w-]++)\s*+{_LABEL}\s*+(?:,|$)")
_CURVE = re.compile(rf"\s*+(?P<id>[\w-]++)\s*+{_LABEL}\s*+\{{(?P<values>[^{{}}]*+)\}}\s*+(?:,|$)")
_VALUE = re.compile(r"(?:(?P<axis>[\w-]++)(?:\s*+:\s*+|\s++))?+(?P<value>\S++)")
_OPTIONS = ("showLegend", "ticks", "max", "min", "graticule")

Curve = tuple[int, str, str]  # its line, its name, its values as they are written


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, axes, curves, told = short_label(title_above(b.settings)), {}, [], {}
    for line, stmt in _whole(bare_lines(lines[1:])):
        word, _, rest = stmt.partition(" ")
        try:
            if is_aside(stmt):
                continue
            if word == "title":
                title = short_label(rest)
            elif word == "axis":
                axes |= {m["id"]: _name(m) for m in _all(_AXIS, rest, "axis cost, speed[\"Top speed\"]")}
            elif word == "curve":
                curves += [(line, _name(m), m["values"]) for m in _all(_CURVE, rest, "curve a[\"Model A\"]{3, 5, 2}")]
            else:
                told |= _options(stmt)
        except ValueError as error:
            b.error(line, str(error))
        if len(axes) > MOST_AXES or len(curves) > MOST_CURVES:
            b.error(line, f"a radar has at most {MOST_AXES} axes and {MOST_CURVES} curves")
            break
    if not b.errors:
        b.chart = Radar(title, tuple(axes.values()), _read_curves(b, list(axes), curves), **told)
        _check(b, b.chart, lines[0][0])


def _whole(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """The values of a curve may go on over the next lines, up to their `}`."""
    whole: list[tuple[int, str]] = []
    left = 0
    for line, stmt in lines:
        if left and whole[-1][1].rfind("{") > whole[-1][1].rfind("}"):
            whole[-1], left = (whole[-1][0], f"{whole[-1][1]} {stmt}"), left - 1
        else:
            whole.append((line, stmt))
            left = _LONGEST_CURVE
    return whole


def _name(m: re.Match) -> str:
    return short_label((m["label"] or "").strip("'")) or m["id"][:200]


def _all(form: re.Pattern, said: str, example: str) -> list[re.Match]:
    found, at = [], 0
    while at < len(said) or not found:
        m = form.match(said, at)
        if m is None:
            raise ValueError(f"cannot read this line: it goes as in {example}")
        found.append(m)
        at = m.end()
    return found


def _options(stmt: str) -> dict:
    told = {}
    for each in stmt.split(","):
        word, _, value = each.strip().partition(" ")
        if word not in _OPTIONS:
            raise ValueError(f"cannot read this line: {short_label(stmt)!r}")
        told |= _option(word, value.strip())
    return told


def _option(word: str, value: str) -> dict:
    if word == "showLegend":
        return {"has_legend": value != "false"}
    if word == "graticule":
        if value not in ("circle", "polygon"):
            raise ValueError("a graticule is circle or polygon")
        return {"polygon": value == "polygon"}
    number = number_in(value)
    if word == "ticks":
        if number is None or not 1 <= number <= MOST_TICKS or number % 1:
            raise ValueError(f"ticks are 1 to {MOST_TICKS}")
        return {"ticks": int(number)}
    if number is None:
        raise ValueError(f"not a number: {short_label(value)!r}")
    return {"high" if word == "max" else "low": number}


def _read_curves(b: Builder, axes: list[str], curves: list[Curve]) -> tuple[Series, ...]:
    read = []
    for line, name, values in curves:
        try:
            read.append(Series("curve", name, _values(axes, values)))
        except ValueError as error:
            b.error(line, str(error))
    return tuple(read)


def _values(axes: list[str], said: str) -> tuple[float, ...]:
    """In the order of the axes, or each after the name of its own."""
    found = [_VALUE.fullmatch(each.strip()) for each in said.split(",") if each.strip()]
    values = [number_in(m["value"]) if m else None for m in found]
    if None in values:
        raise ValueError("cannot read the values: they go as in {3, 5, 2} or {cost: 3, speed: 5}")
    named = [m["axis"] for m in found]
    if any(named):
        by_axis = dict(zip(named, values))
        if set(by_axis) != set(axes):
            raise ValueError(f"the curve needs a value for each axis, and only those: {', '.join(axes)}"[:300])
        return tuple(by_axis[axis] for axis in axes)
    if len(values) != len(axes):
        raise ValueError(f"{len(values)} values for {len(axes)} axes")
    return tuple(values)


def _check(b: Builder, radar: Radar, header: int) -> None:
    if len(radar.axes) < 3 or not radar.curves and not b.errors:
        b.error(header, "nothing to draw: a radar needs three axes or more, axis a, b, c, and a curve, curve x{1, 2, 3}")
    elif radar.high is not None and radar.high - radar.low <= 1e-9 * max(abs(radar.high), abs(radar.low)):
        b.error(header, "the max of a radar is more than its min")
