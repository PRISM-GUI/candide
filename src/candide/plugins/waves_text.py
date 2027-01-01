"""The waves as an agent reads them: the drawing of the Waves tab, for the signals and the times asked for. Pure."""

from __future__ import annotations

import re

from candide.core.vcd import Signal, Waves, WavesError
from candide.core.waves_compare import Compared, compared, summary
from candide.core.waves_draw import as_text, left_width
from candide.core.waves_unknown import unknown_text
from candide.core.waves_view import Row, View, first_signals, time_text
from candide.plugins.hdl_messages import Moment

_COLUMNS = 100
_MOST_ROWS = 60
_MOST_SAID = 10
_TIME = re.compile(r"(\d+(?:\.\d+)?) ?(fs|ps|ns|us|ms|s)")
_EXPONENTS = {"fs": -15, "ps": -12, "ns": -9, "us": -6, "ms": -3, "s": 0}


def waves_text(
    waves: Waves, names: list[str], first: str, last: str, failed_at: Moment | None, note: str, against: tuple[str, Waves] | None = None
) -> str:
    """`against`: other waves and what they are called; without `names`, what differs is then drawn."""
    beside = compared(waves, against[1]) if against else None
    differing = _named(waves, beside.differing) if beside else []
    chosen = [signal for signal in waves.signals if any(name in signal.path for name in names)] if names else differing or first_signals(waves)
    if not chosen:
        raise WavesError(f"no signal named so; there are: {', '.join(signal.path for signal in waves.signals[:_MOST_ROWS])}")
    start = _time(first, waves) if first else 0
    end = min(_time(last, waves), waves.end) if last else waves.end
    if start > end:
        raise WavesError(f"nothing from {first} to {last or 'the end'}: the waves end at {time_text(waves.end, waves.exponent)}")
    cursor = None if failed_at is None else failed_at.in_units_of(waves.exponent)
    view = View(tuple(map(Row, chosen[:_MOST_ROWS])), start, max(end - start, 1) / _COLUMNS, cursor)
    said = [f"From {time_text(start, waves.exponent)} to {time_text(end, waves.exponent)} of {time_text(waves.end, waves.exponent)}."]
    if cursor is not None:
        said.append(f"The test bench failed at {time_text(cursor, waves.exponent)}: the values on the left are those then.")
    said += [_differences(waves, beside, against[0])] if beside else []
    said += filter(None, [note, waves.note, unknown_text(waves), _left_out(waves, chosen[:_MOST_ROWS])])
    return "\n".join([*said, "", as_text(waves, view, left_width(view.rows) + _COLUMNS, beside)])


def _named(waves: Waves, paths: list[str]) -> list[Signal]:
    by_path = {signal.path: signal for signal in waves.signals}
    return [by_path[path] for path in paths]


def _differences(waves: Waves, beside: Compared, title: str) -> str:
    then = [f"{path} at {time_text(beside.starts[path][0], waves.exponent)}" for path in beside.differing[1:_MOST_SAID]]
    return f"Below a signal that differs, that of {title}, and ! where they are apart: {summary(waves, beside)}{', then ' if then else ''}{', '.join(then)}."


def _left_out(waves: Waves, shown: list[Signal]) -> str:
    left = [signal.path for signal in waves.signals if signal not in shown]
    names = ", ".join(left[:_MOST_ROWS])
    return f"Not shown: {names}{', …' if len(left) > _MOST_ROWS else ''}." if left else ""


def _time(text: str, waves: Waves) -> int:
    if (match := _TIME.fullmatch(text.strip())) is None:
        raise WavesError(f'{text!r} is not a time, as "120 ns"')
    return round(float(match[1]) * 10 ** (_EXPONENTS[match[2]] - waves.exponent))
