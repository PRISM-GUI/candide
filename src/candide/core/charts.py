"""Charts of the facts, as data: a query and how to draw its rows. Pure: no window, no database."""

from __future__ import annotations

import datetime
import math
import pathlib
import tomllib
from typing import Literal

import pydantic

BUILT_IN = pathlib.Path(__file__).resolve().parent.parent / "charts.toml"
FILE = "charts.toml"  # the user's own, in the settings folder

Kind = Literal["line", "bars", "rows"]
Series = tuple[list[float], list[float]]
MOST_BARS = 100  # drawn: thousands side by side are a smear, and the list has them all


class Chart(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid", frozen=True)

    name: str
    sql: str
    kind: Kind = "line"
    y: tuple[str, ...] = ()
    detail: str = ""
    open: str = ""
    line: str = ""
    reads: str = ""
    hidden: bool = False
    total: bool = False
    empty: str = "Nothing yet."


class ChartsError(ValueError):
    """A charts file that cannot be read; the message says why."""


def read_charts(path: pathlib.Path) -> list[Chart]:
    try:
        entries = tomllib.loads(path.read_text(encoding="utf-8")).get("chart", [])
        return [Chart.model_validate(entry) for entry in entries]
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise ChartsError(f"{path}: {error}") from error


def layered(built_in: list[Chart], own: list[Chart]) -> dict[str, Chart]:
    """By name; one of the user's replaces ours of the same name."""
    return {chart.name: chart for chart in [*built_in, *own]}


def numeric_columns(rows: list[dict]) -> tuple[str, ...]:
    """What a query without a chart plots: its number columns."""
    return tuple(name for name, value in (rows[0] if rows else {}).items() if _is_number(value))


def series(chart: Chart, rows: list[dict]) -> list[Series]:
    """What to draw for each `y` column; a missing value is skipped."""
    if chart.kind == "rows":
        return []
    if chart.kind == "bars":
        rows = rows[:MOST_BARS]
    points = [
        [(index, float(row[column])) for index, row in enumerate(rows, 1) if _is_number(row.get(column))]
        for column in chart.y
    ]
    shape = bars if chart.kind == "bars" else _line
    return [shape(column) for column in points if column]


def _line(points: list[tuple[int, float]]) -> Series:
    return [float(x) for x, _y in points], [y for _x, y in points]


def bars(points: list[tuple[float, float]], width: float = 1.0) -> Series:
    """The outline of touching bars, each centred on its x."""
    corners = [
        corner
        for x, y in points
        for corner in ((x - width / 2, 0.0), (x - width / 2, y), (x + width / 2, y), (x + width / 2, 0.0))
    ]
    return [x for x, _y in corners], [y for _x, y in corners]


def table(rows: list[dict]) -> tuple[list[str], list[list[str]]]:
    """The titles of the columns, and every row's cells."""
    titles = [name[:1].upper() + name[1:] for name in (rows[0] if rows else {})]
    decimals = {name: _decimals([row.get(name) for row in rows]) for name in (rows[0] if rows else {})}
    return titles, [[_cell(name, value, decimals[name]) for name, value in row.items()] for row in rows]


def _cell(name: str, value, decimals: int) -> str:
    """As `_text`, with the decimals its column shows, so that the numbers compare at a glance."""
    return f"{value:.{decimals}f}" if isinstance(value, float) else _text(name, value)


def _decimals(column: list) -> int:
    """What the numbers of a column need to read as `_text` gives them, within two more than the
    largest one does: a tiny value does not stretch the others."""
    numbers = [value for value in column if isinstance(value, float) and math.isfinite(value)]
    if not numbers:
        return 0
    return min(max(map(_own_decimals, numbers)), _own_decimals(max(numbers, key=abs)) + 2)


def _own_decimals(value: float) -> int:
    return len(f"{float(_text('', value)):.12f}".rstrip("0").partition(".")[2])


def widths(cells: list[list[str]]) -> list[float]:
    """What each column of words needs to show most of them; 0, the usual width, for a short one."""
    longest = [max(map(len, column)) for column in zip(*cells[:_ROWS_MEASURED])]
    return [min(_LETTER * length, _WIDEST) if length > _SHORT else 0.0 for length in longest]


_ROWS_MEASURED, _LETTER, _WIDEST, _SHORT = 200, 7.0, 360.0, 11
_LARGEST = 10


def summary(chart: Chart, rows: list[dict]) -> str:
    """What a chart whose values add up amounts to, and how much of it its largest rows make."""
    if not chart.total or not chart.y:
        return ""
    column = chart.y[0]
    values = sorted((float(row[column]) for row in rows if _is_number(row.get(column))), reverse=True)
    whole = sum(values)
    if whole <= 0:
        return ""
    said = f"{len(values)} rows, {_text(column, whole)} {column} in all"
    if len(values) <= _LARGEST:
        return said
    return f"{said}; the {_LARGEST} largest make {100 * sum(values[:_LARGEST]) / whole:.0f} %"


def labels(rows: list[dict]) -> list[str]:
    """One line a row: its first column, then the others with their names."""
    return ["  \u00b7  ".join(_cells(row)) for row in rows]


def _cells(row: dict) -> list[str]:
    first, *others = row.items()
    return [_text(*first)] + [
        text if name in _SPEAK_FOR_THEMSELVES else f"{name} {text}"
        for name, value in others
        if (text := _text(name, value))
    ]


_SPEAK_FOR_THEMSELVES = {"commit", "path", "result", "severity"}


def _text(name: str, value) -> str:
    if value is None:
        return ""
    if name == "commit":
        return str(value)[:8]
    if isinstance(value, datetime.datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, float):
        return f"{value:.3g}" if abs(value) < 100 else f"{value:.0f}"
    return str(value)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)
