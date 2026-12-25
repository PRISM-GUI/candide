"""The waves as an agent reads them: the drawing of the Waves tab, for the signals and the times asked for. Pure."""

from __future__ import annotations

import re

from candide.core.vcd import Signal, Waves, WavesError
from candide.core.waves_draw import as_text, left_width
from candide.core.waves_view import Row, View, first_signals, time_text
from candide.plugins.hdl_messages import Moment

_COLUMNS = 100
_MOST_ROWS = 60
_TIME = re.compile(r"(\d+(?:\.\d+)?) ?(fs|ps|ns|us|ms|s)")
_EXPONENTS = {"fs": -15, "ps": -12, "ns": -9, "us": -6, "ms": -3, "s": 0}


def waves_text(waves: Waves, names: list[str], first: str, last: str, failed_at: Moment | None, note: str) -> str:
    chosen = [signal for signal in waves.signals if any(name in signal.path for name in names)] if names else first_signals(waves)
    if not chosen:
        raise WavesError(f"no signal named so; there are: {', '.join(signal.path for signal in waves.signals[:_MOST_ROWS])}")
    start = _time(first, waves) if first else 0
    end = _time(last, waves) if last else waves.end
    cursor = None if failed_at is None else failed_at.in_units_of(waves.exponent)
    view = View(tuple(map(Row, chosen[:_MOST_ROWS])), start, max(end - start, 1) / _COLUMNS, cursor)
    said = [f"From {time_text(start, waves.exponent)} to {time_text(end, waves.exponent)} of {time_text(waves.end, waves.exponent)}."]
    if cursor is not None:
        said.append(f"The test bench failed at {time_text(cursor, waves.exponent)}: the values on the left are those then.")
    said += filter(None, [note, waves.note, _left_out(waves, chosen[:_MOST_ROWS])])
    return "\n".join([*said, "", as_text(waves, view, left_width(view.rows) + _COLUMNS)])


def _left_out(waves: Waves, shown: list[Signal]) -> str:
    left = [signal.path for signal in waves.signals if signal not in shown]
    names = ", ".join(left[:_MOST_ROWS])
    return f"Not shown: {names}{', …' if len(left) > _MOST_ROWS else ''}." if left else ""


def _time(text: str, waves: Waves) -> int:
    if (match := _TIME.fullmatch(text.strip())) is None:
        raise WavesError(f'{text!r} is not a time, as "120 ns"')
    return round(float(match[1]) * 10 ** (_EXPONENTS[match[2]] - waves.exponent))
