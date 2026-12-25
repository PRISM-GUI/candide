"""Charts: pie, and xychart with its bars and lines."""

import math
import re

from candide.core.mermaid.builder import Builder, is_looks
from candide.core.mermaid.model import Chart, Series
from candide.core.mermaid.text import one_line, without_end

PIE = re.compile(r"^pie(?=\s|$)")
XY = re.compile(r"^xychart(?:-beta)?(?:\s+(?P<way>horizontal|vertical))?$")

MOST_VALUES, MOST_SERIES, MOST_SLICES = 1000, 8, 100
_LARGEST, _SMALLEST = 1e15, 1e-100
_LABEL = 200  # letters kept
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)
_SLICE = re.compile(r"""^("[^"]*"|'[^']*')\s*:\s*(\S+)$""")
_TOKEN = re.compile(r'"[^"]*"|[\[\],"]|-->|(?:(?!-->)[^\s"\[\],])+')

Tokens = list[str]


def read_pie(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header, which may hold the title."""
    first, header = lines[0]
    title, shows, slices = "", False, {}
    for line, stmt in _statements([(first, header.strip().removeprefix("pie")), *lines[1:]]):
        if stmt.split()[0] == "showData":
            shows, stmt = True, stmt.removeprefix("showData").strip()
        if stmt.split(maxsplit=1)[:1] == ["title"]:
            title = _label(stmt.removeprefix("title"))
        elif stmt and not is_looks(stmt):
            _read_slice(b, slices, stmt, line)
    if not b.errors and sum(slices.values()) <= 0:
        b.error(first, 'nothing to draw: a pie needs lines such as "Dogs" : 386')
    largest_first = sorted(slices.items(), key=lambda named: -named[1])
    names, values = zip(*largest_first) if slices else ((), ())
    b.chart = Chart("pie", title, names, (Series("bar", "", values),), horizontal=True, shows_values=shows)


def _read_slice(b: Builder, slices: dict[str, float], stmt: str, line: int) -> None:
    m = _SLICE.match(stmt)
    value = _number(m[2]) if m else None
    if value is None:
        b.error(line, f"cannot read this line: {stmt!r}")
    elif value < 0:
        b.error(line, "a slice cannot be less than 0")
    elif len(slices) == MOST_SLICES:
        b.error(line, f"a pie has at most {MOST_SLICES} slices")
    else:
        name = _label(m[1][1:-1])
        slices[name] = slices.get(name, 0.0) + value


def read_xy(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    first, header = lines[0]
    told: dict = {}  # fields of the Chart
    series: list[tuple[int, Series]] = []
    for line, stmt in _statements(lines[1:]):
        if is_looks(stmt) and not stmt.startswith("title"):
            continue
        word, *tokens = _TOKEN.findall(stmt)
        if word == "title":
            told["title"] = _label(stmt.removeprefix("title"))
        elif '"' in tokens:
            b.error(line, "a quote is never closed")
        elif word in ("x-axis", "y-axis"):
            _read_axis(b, told, word[0], tokens, line)
        elif word in ("bar", "line"):
            _read_series(b, series, word, tokens, line)
        else:
            b.error(line, f"cannot read this line: {stmt!r}")
    names = told.get("names", ())
    for line, each in series:
        if names and len(each.values) > len(names):
            b.error(line, f"{len(each.values)} values for the {len(names)} names of the x-axis")
    if not series and not b.errors:
        b.error(first, "nothing to draw: a chart needs a line such as bar [3, 5, 2]")
    b.chart = Chart("xychart", series=tuple(each for _line, each in series), horizontal=XY.match(header)["way"] == "horizontal", **told)


def _read_axis(b: Builder, told: dict, axis: str, tokens: Tokens, line: int) -> None:
    if "[" in tokens:
        at = tokens.index("[")
        names, tokens = _items(tokens[at:]), tokens[:at]
        if names is None or axis == "y":
            b.error(line, "an x-axis has names, as in x-axis [a, b]; a y-axis a range, as in y-axis 0 --> 10")
            return
        if len(names) > MOST_VALUES:
            b.error(line, f"an axis has at most {MOST_VALUES} names")
            return
        told["names"] = tuple(_label(name) for name in names)
    elif "-->" in tokens:
        ends = [_number(end) for end in tokens[-3::2]] if tokens[-2:-1] == ["-->"] and len(tokens) > 2 else []
        if len(ends) != 2 or None in ends or ends[1] - ends[0] <= 1e-9 * max(map(abs, ends)):  # too near to tell apart
            b.error(line, "a range goes from a number up to another, as in 0 --> 10")
            return
        told[f"{axis}_range"], tokens = tuple(ends), tokens[:-3]
    told[f"{axis}_title"] = _label(" ".join(tokens))


def _read_series(b: Builder, series: list[tuple[int, Series]], kind: str, tokens: Tokens, line: int) -> None:
    at = tokens.index("[") if "[" in tokens else len(tokens)
    items = _items(tokens[at:])
    if items is None:
        b.error(line, f"cannot read the values: they go as in {kind} [3, 5, 2]")
        return
    values = [_number(item) for item in items]
    if None in values:
        b.error(line, f"not a number: {items[values.index(None)]!r}")
    elif len(values) > MOST_VALUES:
        b.error(line, f"a {kind} has at most {MOST_VALUES} values")
    elif len(series) == MOST_SERIES:
        b.error(line, f"a chart has at most {MOST_SERIES} bars and lines")
    else:
        series.append((line, Series(kind, _label(" ".join(tokens[:at])), tuple(values))))


def _items(tokens: Tokens) -> list[str] | None:
    """What a `[a, b c]` holds; None when it is not one, or one of its items is missing."""
    if len(tokens) < 3 or tokens[0] != "[" or tokens[-1] != "]":
        return None
    items: list[list[str]] = [[]]
    for token in tokens[1:-1]:
        if token in ("[", "]", '"'):
            return None
        if token == ",":
            items.append([])
        else:
            items[-1].append(token)
    return [" ".join(item) for item in items] if all(items) else None


def _statements(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    bare = ((line, without_end(raw.strip())) for line, raw in lines)
    return [(line, stmt) for line, stmt in bare if stmt]


def _number(word: str) -> float | None:
    value = float(word) if len(word) < 40 and _NUMBER.fullmatch(word) else math.inf
    if abs(value) > _LARGEST:
        return None
    return value if abs(value) > _SMALLEST else 0.0


def _label(raw: str) -> str:
    return one_line(raw[: 2 * _LABEL])[:_LABEL]
