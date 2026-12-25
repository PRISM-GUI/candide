"""The waves as lines of coloured letters: a terminal shows them, and an agent reads them as text. Pure."""

from __future__ import annotations

import itertools

from candide.core.ansi import strip_ansi
from candide.core.vcd import Signal, Waves
from candide.core.waves_view import Row, View, time_text, value_text

HEADER = 1  # lines above the first row
VALUE = 12
_LONGEST_NAME = 28
_TICKS = 14  # columns between two times, at least
LOW, HIGH, FLOATING, UNKNOWN, MANY = "\u2581", "\u2587", "\u2500", "x", "\u2592"
_PLAIN, _DIM, _BOLD, _BIT, _BAD, _FLOAT, _BUS, _PICKED = "", "2", "1", "32", "31", "33", "36", "7"
_CURSOR, _MARKER = "45", "44"  # the background of its column
_LEVELS = {"0": (LOW, _BIT), "l": (LOW, _BIT), "1": (HIGH, _BIT), "h": (HIGH, _BIT), "z": (FLOATING, _FLOAT)}

Cell = tuple[str, str]  # a letter and its style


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


def drawn(waves: Waves, view: View, columns: int, lines: int) -> list[str]:
    """`columns` and `lines` of the whole picture, names and times too."""
    left = left_width(view.rows)
    room = max(columns - left, 1)
    names = names_of(view.rows)
    picture = [_time_line(waves, view, left) + _marked(_ruler(waves, view, room), view)]
    for number in range(view.top, min(len(view.rows), view.top + lines - HEADER)):
        row = view.rows[number]
        picture.append(
            _label(names[number], row, view, number == view.selected) + _marked(_wave(waves, row, view, room), view)
        )
    return [_ansi(cells) for cells in picture]


def as_text(waves: Waves, view: View, columns: int) -> str:
    return "\n".join(strip_ansi(line).rstrip() for line in drawn(waves, view, columns, len(view.rows) + HEADER))


def _fitted(text: str, width: int) -> str:
    return text.ljust(width) if len(text) < width else text[: width - 2] + "\u2026 "


def _cells(text: str, style: str) -> list[Cell]:
    return [(letter, style) for letter in text]


def _time_line(waves: Waves, view: View, left: int) -> list[Cell]:
    said = "" if view.cursor is None else time_text(view.cursor, waves.exponent)
    if view.cursor is not None and view.marker is not None:
        said += f"  \u0394 {time_text(abs(view.cursor - view.marker), waves.exponent)}"
    return _cells(_fitted(said, left), _BOLD)


def _label(name: str, row: Row, view: View, picked: bool) -> list[Cell]:
    value = None if view.cursor is None else row.signal.trace.at(view.cursor)
    text = value_text(value, row.signal, row.radix)
    width = name_width(view.rows)
    return _cells(_fitted(name, width - 1), _PICKED if picked else _PLAIN) + [(" ", "")] + _cells(_fitted(text, VALUE), _BOLD)


def _ruler(waves: Waves, view: View, columns: int) -> list[Cell]:
    line = [" "] * columns
    step = _round_step(view.scale * _TICKS)
    time = -int(-view.start // step) * step
    while (column := view.column_of(time)) < columns:
        said = f"\u2502{time_text(time, waves.exponent)}"
        said = said if column + len(said) <= columns else said[0]
        line[column : column + len(said)] = said
        time += step
    return [(letter, _DIM) for letter in line]


def _round_step(least: float) -> int:
    power = 1
    while power * 5 < least:
        power *= 10
    return next(step for step in (power, 2 * power, 5 * power, 10 * power) if step >= least or step == 10 * power)


def _wave(waves: Waves, row: Row, view: View, columns: int) -> list[Cell]:
    seen = _seen(row.signal, view, min(columns, view.column_of(waves.end) + 1))
    one_bit = row.signal.kind == "bits" and row.signal.width == 1
    cells = [_level(row.signal, *each) for each in seen] if one_bit else _bus(row, seen)
    return cells + [(" ", _PLAIN)] * (columns - len(cells))


def _seen(signal: Signal, view: View, columns: int) -> list[tuple[int, int]]:
    """For each column, which change holds at its end, and how many fall in it."""
    ends = [signal.trace.index_at(_last_time(view, column)) for column in range(-1, columns)]
    return [(now, now - before) for before, now in itertools.pairwise(ends)]


def _last_time(view: View, column: int) -> int:
    edge = view.time_at(column + 1)
    whole = round(edge)
    return whole - 1 if abs(edge - whole) < 1e-6 * max(1.0, abs(edge)) else int(edge // 1)


def _level(signal: Signal, index: int, changes: int) -> Cell:
    if index < 0:
        return " ", _PLAIN
    if changes > 1:
        return MANY, _BIT
    return _LEVELS.get(signal.trace.values[index], (UNKNOWN, _BAD))


def _bus(row: Row, seen: list[tuple[int, int]]) -> list[Cell]:
    cells: list[Cell] = []
    for (index, _many), group in itertools.groupby(seen, key=lambda each: (each[0], each[1] > 1)):
        columns = list(group)
        changed = columns[0][1]
        cells += _held(row, index, changed, len(columns))
    return cells


def _held(row: Row, index: int, changed: int, width: int) -> list[Cell]:
    """One value as long as it lasts, a bar where it starts."""
    if index < 0:
        return [(" ", _PLAIN)] * width
    if changed > 1:
        return [(MANY, _BUS)] * width
    value = row.signal.trace.values[index]
    text = ("\u2502" if changed else "") + value_text(value, row.signal, row.radix)
    if len(text) > width:
        text = text[: width - 1] + ("\u2026" if width > 1 else "\u2502")
    unknown = row.signal.kind == "bits" and value.strip("01")
    return _cells(text.ljust(width), _BAD if unknown else _BUS)


def _marked(cells: list[Cell], view: View) -> list[Cell]:
    for time, style in ((view.marker, _MARKER), (view.cursor, _CURSOR)):
        column = -1 if time is None else view.column_of(time)
        if 0 <= column < len(cells):
            letter, own = cells[column]
            cells[column] = letter, f"{own};{style}" if own else style
    return cells


def _ansi(cells: list[Cell]) -> str:
    return "".join(
        f"\x1b[0;{style}m{''.join(letter for letter, _style in run)}" if style else f"\x1b[0m{''.join(letter for letter, _style in run)}"
        for style, run in itertools.groupby(cells, key=lambda cell: cell[1])
    ) + "\x1b[0m"
