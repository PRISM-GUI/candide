"""What is written along an axis, and where: round numbers, powers of ten, dates. A place is in the axis's own measure: the
decimal logarithm of what a logarithmic one says, the seconds since 1970 of a date."""

from __future__ import annotations

import calendar
import math
from datetime import UTC, datetime, timedelta

from candide.core.chart_svg import number, round_step

Ticks = list[tuple[float, str]]
_MINUTE, _HOUR, _DAY = 60, 3600, 86400
_MONTH = 30.4 * _DAY
_STEPS = (1, 2, 5, 10, 15, 30, *(_MINUTE * n for n in (1, 2, 5, 10, 15, 30)), *(_HOUR * n for n in (1, 2, 3, 6, 12)), *(_DAY * n for n in (1, 2, 7, 14)))
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _when(seconds: float) -> datetime:
    """Not by `fromtimestamp`, which refuses what is before 1970 on Windows."""
    return _EPOCH + timedelta(seconds=seconds)


def linear_ticks(low: float, high: float, most: int) -> Ticks:
    step = round_step((high - low) / most)
    return [(step * at, number(step * at)) for at in range(math.ceil(low / step - 1e-9), math.floor(high / step + 1e-9) + 1)]


def log_ticks(low: float, high: float, most: int) -> Ticks:
    """Powers of ten, one in a few when there are many; round numbers between them on a short axis."""
    if high - low < 1:
        ends = 10.0**low, 10.0**high
        return [(math.log10(value), text) for value, text in linear_ticks(*ends, most) if value > 0]
    step = max(1, math.ceil((high - low) / most))
    return [(float(power), f"{10.0**power:g}") for power in range(math.ceil(low - 1e-9), math.floor(high + 1e-9) + 1) if power % step == 0]


def date_ticks(low: float, high: float, most: int) -> Ticks:
    """The first says its day and its year; the others what changes."""
    least = (high - low) / most
    step = round_step(least) if least < _STEPS[0] else next((step for step in _STEPS if step >= least), None)
    if least < _STEPS[0]:
        places = [place for place, _text in linear_ticks(low, high, most)]
    elif step is not None:
        places = [step * at for at in range(math.ceil(low / step), math.floor(high / step) + 1)]
    else:
        places = _months(low, high, least)
    return [(place, _date_text(place, step or _MONTH, first=at == 0)) for at, place in enumerate(places)]


def _months(low: float, high: float, least: float) -> list[float]:
    """The first days of months, or of years."""
    months = next((months for months in (1, 3, 6) if months * _MONTH >= least), None) or 12 * max(1, round(round_step(least / (12 * _MONTH))))
    first, last = (_when(end) for end in (low, high))
    at = (first.year * 12 + first.month - 1) // months * months
    places = [calendar.timegm((month // 12, month % 12 + 1, 1, 0, 0, 0)) for month in range(at, last.year * 12 + last.month, months) if month >= 12]
    return [float(place) for place in places if low <= place <= high]


def _date_text(place: float, step: float, *, first: bool) -> str:
    when = _when(place)
    day = f"{when.day} {calendar.month_abbr[when.month]}"
    if step >= _MONTH:
        return f"{when.year}" if when.month == 1 and not first else f"{calendar.month_abbr[when.month]} {when.year}"
    if step >= _DAY:
        return f"{day} {when.year}" if first else day
    if step >= 1 and when.hour == when.minute == when.second == 0:
        return f"{day} {when.year}" if first else day
    clock = f"{when:%H:%M}" if step >= _MINUTE else f"{when:%H:%M:%S}" if step >= 1 else f"{when:%H:%M:%S.%f}".rstrip("0").rstrip(".")
    return f"{clock}, {day} {when.year}" if first else clock
