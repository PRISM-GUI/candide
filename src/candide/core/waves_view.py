"""What part of the waves shows, and how: the rows, the times from the left to the right edge, the cursor. Pure."""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

from candide.core.vcd import Signal, Waves

RADICES = ("hex", "dec", "signed", "bin")
_FIRST = 40  # signals shown before the user chooses
_CLOSEST = 0.01  # units of time a column
_UNITS = ((0, "s"), (-3, "ms"), (-6, "us"), (-9, "ns"), (-12, "ps"), (-15, "fs"))


@dataclass(frozen=True)
class Row:
    signal: Signal
    radix: str = "hex"


@dataclass(frozen=True)
class View:
    rows: tuple[Row, ...] = ()
    start: float = 0.0  # the time at the left edge
    scale: float = 1.0  # units of time a column
    cursor: int | None = None
    marker: int | None = None  # the other end of a time measured
    selected: int = 0
    top: int = 0  # the first row in sight

    def time_at(self, column: float) -> float:
        return self.start + column * self.scale

    def column_of(self, time: float) -> int:
        return math.floor((time - self.start) / self.scale + 1e-9)


def first_signals(waves: Waves) -> list[Signal]:
    """Those to show before a choice: the test bench's own, then what is inside; a wire once, by its outermost name. No
    parameter: it never changes."""
    seen, found = set(), []
    for signal in sorted(waves.signals, key=lambda signal: len(signal.scope)):
        if id(signal.trace) not in seen and not signal.constant:
            seen.add(id(signal.trace))
            found.append(signal)
    return found[:_FIRST]


def signals_named(waves: Waves, name: str, inside: tuple[str, ...] = ()) -> list[Signal]:
    """The outermost first, a wire once. The letters' case does not matter: in VHDL a simulator may write its own.
    `inside`: only those of the module at the end of that way, when it has any."""
    found = [signal for signal in waves.signals if signal.name.lower() == name.lower()]
    end = [each.lower() for each in inside]
    found = [signal for signal in found if end and [each.lower() for each in signal.scope[-len(end):]] == end] or found
    once = {id(signal.trace): signal for signal in sorted(found, key=lambda signal: -len(signal.scope))}
    return sorted(once.values(), key=lambda signal: len(signal.scope))


def with_rows(view: View, signals: list[Signal]) -> View:
    """Rows for them too, the first of them selected."""
    shown = {row.signal.path for row in view.rows}
    rows = (*view.rows, *(Row(signal) for signal in signals if signal.path not in shown))
    first = next(at for at, row in enumerate(rows) if row.signal.path == signals[0].path)
    return dataclasses.replace(view, rows=rows, selected=first)


def fitted(view: View, waves: Waves, columns: int) -> View:
    return dataclasses.replace(view, start=0.0, scale=_whole(waves, columns))


def zoomed(view: View, waves: Waves, columns: int, factor: float, column: float) -> View:
    """`factor` above 1 looks closer; the time at `column` stays there."""
    scale = min(max(view.scale / factor, _CLOSEST), _whole(waves, columns))
    return moved(dataclasses.replace(view, start=view.time_at(column) - column * scale, scale=scale), waves, columns, 0)


def moved(view: View, waves: Waves, columns: int, by: float) -> View:
    last = max(0.0, waves.end - columns * view.scale / 2)
    return dataclasses.replace(view, start=min(max(view.start + by * view.scale, 0.0), last))


def scrolled(view: View, by: int, lines: int) -> View:
    return dataclasses.replace(view, top=min(max(view.top + by, 0), max(0, len(view.rows) - lines)))


def selected(view: View, row: int, lines: int) -> View:
    row = min(max(row, 0), max(0, len(view.rows) - 1))
    top = min(max(view.top, row - lines + 1), row)
    return dataclasses.replace(view, selected=row, top=top)


def pointed(view: View, waves: Waves, column: int, row: int | None) -> View:
    """The cursor at a column, on the change the row has there if it has one."""
    first, last = view.time_at(column), view.time_at(column + 1)
    time = min(max(round(first), 0), waves.end)
    if row is not None and 0 <= row < len(view.rows):
        change = view.rows[row].signal.trace.next_change(math.ceil(first) - 1)
        time = change if change is not None and change < last else time
    return dataclasses.replace(view, cursor=time)


def at_time(view: View, waves: Waves, columns: int, time: int) -> View:
    """The cursor there, and in sight."""
    view = dataclasses.replace(view, cursor=min(max(time, 0), waves.end))
    if 0 <= view.column_of(view.cursor) < columns:
        return view
    return moved(dataclasses.replace(view, start=view.cursor - columns * view.scale / 2), waves, columns, 0)


def at_change(view: View, waves: Waves, columns: int, forward: bool) -> View:
    """The cursor on the selected row's next change, or the one before."""
    if not view.rows:
        return view
    trace, here = view.rows[view.selected].signal.trace, view.cursor
    if here is None:
        here = -1 if forward else waves.end + 1
    time = trace.next_change(here) if forward else trace.previous_change(here)
    return view if time is None else at_time(view, waves, columns, time)


def next_radix(view: View, row: int) -> View:
    return with_radix(view, row, RADICES[(RADICES.index(view.rows[row].radix) + 1) % len(RADICES)])


def with_radix(view: View, row: int, radix: str) -> View:
    rows = list(view.rows)
    rows[row] = dataclasses.replace(rows[row], radix=radix)
    return dataclasses.replace(view, rows=tuple(rows))


def shifted(view: View, by: int) -> View:
    """The selected row that much further down, or up, and still selected."""
    rows = list(view.rows)
    to = min(max(view.selected + by, 0), len(rows) - 1)
    rows.insert(to, rows.pop(view.selected))
    return dataclasses.replace(view, rows=tuple(rows), selected=to)


def time_text(time: int, exponent: int) -> str:
    """In the largest unit that keeps it above one: 12500 ps is 12.5 ns."""
    if time == 0:
        return "0 ns"
    digits = len(str(abs(time)))
    power, unit = next(
        ((power, unit) for power, unit in _UNITS if digits + exponent > power), _UNITS[-1]
    )
    return f"{_scaled(time, power - exponent)} {unit}"


def _scaled(time: int, places: int) -> str:
    if places <= 0:
        return str(time * 10**-places)
    whole, rest = divmod(abs(time), 10**places)
    decimals = f"{rest:0{places}d}".rstrip("0")
    return ("-" if time < 0 else "") + (f"{whole}.{decimals}" if decimals else str(whole))


def value_text(value: str | None, signal: Signal, radix: str) -> str:
    if value is None or signal.kind != "bits" or signal.width == 1:
        return value or ""
    if radix == "bin":
        return _extended(value, signal.width)
    known = not value.strip("01")
    if radix == "hex" or not known or signal.width > 1024:
        return _hex(value, signal.width)
    number = int(value, 2)
    negative = radix == "signed" and len(value) == signal.width and value[0] == "1"
    return str(number - (1 << signal.width) if negative else number)


def same_value(one: str | None, two: str | None, bits: int) -> bool:
    """A simulator may leave out the zeros on the left, another one writes them. `bits`: 0 for a text or a real number."""
    if one == two or one is None or two is None or not bits:
        return one == two
    return _extended(one, bits) == _extended(two, bits)


def _extended(value: str, width: int) -> str:
    left = value[0] if value[:1] not in ("0", "1", "") else "0"
    return value.rjust(width, left)[-width:]


def _hex(value: str, width: int) -> str:
    bits = _extended(value, width).rjust(-(-width // 4) * 4, "0" if not value.strip("01") else value[0])
    return "".join(_digit(bits[at : at + 4]) for at in range(0, len(bits), 4))


def _digit(bits: str) -> str:
    if not bits.strip("01"):
        return f"{int(bits, 2):X}"
    return bits[0] if len(set(bits)) == 1 else "x"


def _whole(waves: Waves, columns: int) -> float:
    return max(waves.end, 1) / max(columns - 1, 1)
