"""The waves as lines of text, for an agent to read. The window shows them in a plot (core/waves_plot.py). Pure."""

from __future__ import annotations

import itertools

from candide.core.vcd import Signal, Waves
from candide.core.waves_compare import Compared, differs
from candide.core.waves_view import Row, View, time_text, value_text

VALUE = 12
_LONGEST_NAME = 28
_TICKS = 14  # columns between two times, at least
LOW, HIGH, FLOATING, UNKNOWN, MANY = "\u2581", "\u2587", "\u2500", "x", "\u2592"
_APART = "!"  # under what is not as in the other waves
_LEVELS = {"0": LOW, "l": LOW, "1": HIGH, "h": HIGH, "z": FLOATING}


def names_of(rows: tuple[Row, ...]) -> list[str]:
    """Without the modules all have in common."""
    scopes = [row.signal.scope for row in rows]
    shared = len(list(itertools.takewhile(lambda level: len(set(level)) == 1, zip(*scopes))))
    return [".".join((*row.signal.scope[shared:], row.signal.name)) for row in rows]


def name_width(rows: tuple[Row, ...]) -> int:
    return min(max((len(name) for name in names_of(rows)), default=0), _LONGEST_NAME) + 2


def left_width(rows: tuple[Row, ...]) -> int:
    """The columns before the waves: the names and the values at the cursor."""
    return name_width(rows) + VALUE


def as_text(waves: Waves, view: View, columns: int, beside: Compared | None = None) -> str:
    """`columns` of the whole, names and values too. `beside`: other waves; a signal that differs has its other values below it,
    and marks below these."""
    left = left_width(view.rows)
    room = max(columns - left, 1)
    lines = [_time_line(waves, view, left) + _ruler(waves, view, room)]
    for name, row in zip(names_of(view.rows), view.rows):
        lines.append(_label(name, row, row.signal, view) + _wave(waves.end, row, view, room))
        if beside is not None and row.signal.path in beside.starts:
            lines += _below(waves, row, view, room, beside)
    return "\n".join(line.rstrip() for line in lines)


def _fitted(text: str, width: int) -> str:
    return text.ljust(width) if len(text) < width else text[: width - 2] + "\u2026 "


def _time_line(waves: Waves, view: View, left: int) -> str:
    said = "" if view.cursor is None else time_text(view.cursor, waves.exponent)
    if view.cursor is not None and view.marker is not None:
        said += f"  \u0394 {time_text(abs(view.cursor - view.marker), waves.exponent)}"
    return _fitted(said, left)


def _label(name: str, row: Row, signal: Signal, view: View) -> str:
    value = None if view.cursor is None else signal.trace.at(view.cursor)
    return _fitted(name, name_width(view.rows)) + _fitted(value_text(value, signal, row.radix), VALUE)


def _ruler(waves: Waves, view: View, columns: int) -> str:
    line = [" "] * columns
    step = _round_step(view.scale * _TICKS)
    time = -int(-view.start // step) * step
    while (column := view.column_of(time)) < columns:
        said = f"\u2502{time_text(time, waves.exponent)}"
        said = said if column + len(said) <= columns else said[0]
        line[column : column + len(said)] = said
        time += step
    return "".join(line)


def _round_step(least: float) -> int:
    power = 1
    while power * 5 < least:
        power *= 10
    return next(step for step in (power, 2 * power, 5 * power, 10 * power) if step >= least or step == 10 * power)


def _below(waves: Waves, row: Row, view: View, columns: int, beside: Compared) -> list[str]:
    other = beside.others[row.signal.path]
    marks = [_APART if _differ(row.signal, other, view, column, beside, min(waves.end, beside.end)) else " " for column in range(columns)]
    return [_label("", row, other, view) + _wave(beside.end, Row(other, row.radix), view, columns), " " * left_width(view.rows) + "".join(marks)]


def _differ(signal: Signal, other: Signal, view: View, column: int, beside: Compared, end: int) -> bool:
    last = _last_time(view, column)
    if signal.path not in beside.starts or view.time_at(column) > end:
        return False
    return differs(signal, other, min(last, end)) or beside.starts_in(signal.path, view.time_at(column), last + 1)


def _wave(end: int, row: Row, view: View, columns: int) -> str:
    seen = _seen(row.signal, view, min(columns, view.column_of(end) + 1))
    one_bit = row.signal.kind == "bits" and row.signal.width == 1
    return ("".join(_level(row.signal, *each) for each in seen) if one_bit else _bus(row, seen)).ljust(columns)


def _seen(signal: Signal, view: View, columns: int) -> list[tuple[int, int]]:
    """For each column, which change holds at its end, and how many fall in it."""
    ends = [signal.trace.index_at(_last_time(view, column)) for column in range(-1, columns)]
    return [(now, now - before) for before, now in itertools.pairwise(ends)]


def _last_time(view: View, column: int) -> int:
    edge = view.time_at(column + 1)
    whole = round(edge)
    return whole - 1 if abs(edge - whole) < 1e-6 * max(1.0, abs(edge)) else int(edge // 1)


def _level(signal: Signal, index: int, changes: int) -> str:
    if index < 0:
        return " "
    return MANY if changes > 1 else _LEVELS.get(signal.trace.values[index], UNKNOWN)


def _bus(row: Row, seen: list[tuple[int, int]]) -> str:
    held = []
    for (index, _many), group in itertools.groupby(seen, key=lambda each: (each[0], each[1] > 1)):
        columns = list(group)
        held.append(_held(row, index, columns[0][1], len(columns)))
    return "".join(held)


def _held(row: Row, index: int, changed: int, width: int) -> str:
    """One value as long as it lasts, a bar where it starts."""
    if index < 0:
        return " " * width
    if changed > 1:
        return MANY * width
    text = ("\u2502" if changed else "") + value_text(row.signal.trace.values[index], row.signal, row.radix)
    if len(text) > width:
        text = text[: width - 1] + ("\u2026" if width > 1 else "\u2502")
    return text.ljust(width)
