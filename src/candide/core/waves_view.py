"""What part of the waves shows, and how: the rows, the times from the left to the right edge, the cursor. Pure."""

from __future__ import annotations

import dataclasses
import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from candide.core.vcd import MADE_UP, Signal, Waves

RADICES = ("names", "hex", "dec", "signed", "bin", "oct", "ascii")
CURVE_HEIGHTS = (3, 6, 12, 24)  # in lines
_WIDEST_DECIMAL = 256  # bits, as in PRISM's plot
_FIRST = 40  # signals shown before the user chooses
_UNITS = ((0, "s"), (-3, "ms"), (-6, "us"), (-9, "ns"), (-12, "ps"), (-15, "fs"))


@dataclass(frozen=True)
class Row:
    signal: Signal
    radix: str = "names"
    curve: bool = False  # a line as high as the value
    color: str = ""  # "#rrggbb"; "": the theme's
    tall: int = CURVE_HEIGHTS[0]  # the lines a curve takes
    names: Mapping[int, str] = field(default_factory=dict, compare=False)  # what the code calls its values

    @property
    def written(self) -> str:
        """The radix it is shown in: hexadecimal when the code has no names for its values."""
        return "hex" if self.radix == "names" and not self.names else self.radix

    @property
    def ways(self) -> tuple[str, ...]:
        return RADICES if self.names else RADICES[1:]

    def text(self, value: str | None, signal: Signal | None = None) -> str:
        """`signal`: the same one in other waves."""
        if self.written == "names" and value and not value.strip("01") and int(value, 2) in self.names:
            return self.names[int(value, 2)]
        return value_text(value, signal or self.signal, "hex" if self.written == "names" else self.written)


@dataclass(frozen=True)
class View:
    rows: tuple[Row, ...] = ()
    start: float = 0.0  # the time at the left edge
    scale: float = 1.0  # units of time a column
    cursor: int | None = None
    marker: int | None = None  # the other end of a time measured
    selected: int = 0

    def time_at(self, column: float) -> float:
        return self.start + column * self.scale

    def column_of(self, time: float) -> int:
        return math.floor((time - self.start) / self.scale + 1e-9)


def shared_scope(rows: Sequence[Row]) -> int:
    """How many modules, from the outermost, all the rows are in."""
    return len(list(itertools.takewhile(lambda level: len(set(level)) == 1, zip(*(row.signal.scope for row in rows)))))


def first_signals(waves: Waves) -> list[Signal]:
    """Those to show before a choice: the test bench's own, then what is inside; a wire once, by its outermost name. No
    parameter: it never changes."""
    seen, found = set(), []
    written = [signal for signal in waves.signals if signal.scope[:1] != (MADE_UP,)]
    for signal in sorted(written, key=lambda signal: len(signal.scope)):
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


def selected(view: View, row: int) -> View:
    return dataclasses.replace(view, selected=min(max(row, 0), max(0, len(view.rows) - 1)))


def next_radix(view: View, row: int) -> View:
    ways = view.rows[row].ways
    return with_radix(view, row, ways[(ways.index(view.rows[row].written) + 1) % len(ways)])


def with_radix(view: View, row: int, radix: str) -> View:
    return with_look(view, row, radix=radix)


def names_that_fit(signal: Signal, names: Mapping[int, str]) -> Mapping[int, str]:
    """Nothing when it takes a value without a name: a counter compared with a constant is not a list of names."""
    known = {int(value, 2) for value in set(signal.trace.values) if value and not value.strip("01")}
    return names if len(names) > 1 and known <= names.keys() else {}


def values_of(row: Row, most: int) -> dict[str, str]:
    """What it is at any time, as it is written, in the order of the first times; and the value as the file has it."""
    return {row.text(value): value for value in itertools.islice(dict.fromkeys(row.signal.trace.values), most)}


def next_time_it_is(signal: Signal, value: str, after: int) -> int | None:
    """After the last one, the first one again."""
    trace = signal.trace
    first = trace.index_at(after) + 1
    order = itertools.chain(range(first, len(trace.values)), range(first))
    return next((trace.times[index] for index in order if trace.values[index] == value), None)


def with_look(view: View, row: int, **look) -> View:
    rows = list(view.rows)
    rows[row] = dataclasses.replace(rows[row], **look)
    return dataclasses.replace(view, rows=tuple(rows))


def with_height(view: View, row: int, by: int) -> View:
    """Its curve one of CURVE_HEIGHTS taller, or lower; as it is when there is none."""
    at = CURVE_HEIGHTS.index(view.rows[row].tall) + by
    return with_look(view, row, tall=CURVE_HEIGHTS[min(max(at, 0), len(CURVE_HEIGHTS) - 1)])


def shifted(view: View, by: int) -> View:
    """The selected row that much further down, or up, and still selected."""
    rows = list(view.rows)
    to = min(max(view.selected + by, 0), len(rows) - 1)
    rows.insert(to, rows.pop(view.selected))
    return dataclasses.replace(view, rows=tuple(rows), selected=to)


def reordered(view: View, order: list[int]) -> View:
    """`order`: where each row was. The one selected stays so."""
    at = order.index(view.selected) if view.selected in order else 0
    return dataclasses.replace(view, rows=tuple(view.rows[row] for row in order), selected=at)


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
    if radix == "oct":
        return _digits(value, signal.width, 3)
    if radix == "ascii" and not value.strip("01"):
        return "".join(_letter(byte) for byte in int(value, 2).to_bytes(-(-signal.width // 8), "big"))
    known = not value.strip("01")
    if radix == "hex" or not known or signal.width > _WIDEST_DECIMAL:
        return _digits(value, signal.width, 4)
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


def _digits(value: str, width: int, each: int) -> str:
    """Of so many bits each: 4 for hexadecimal."""
    bits = _extended(value, width).rjust(-(-width // each) * each, "0" if not value.strip("01") else value[0])
    return "".join(_digit(bits[at : at + each]) for at in range(0, len(bits), each))


def _letter(byte: int) -> str:
    return chr(byte) if 32 <= byte < 127 else "."


def _digit(bits: str) -> str:
    if not bits.strip("01"):
        return f"{int(bits, 2):X}"
    return bits[0] if len(set(bits)) == 1 else "x"
