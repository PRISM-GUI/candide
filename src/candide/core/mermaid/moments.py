"""Dates as a gantt's `dateFormat` writes them (day.js's letters), and lengths of time such as `3d`."""

import calendar
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_PARTS = {  # what each run of letters matches, and the part of a date it gives
    "YYYY": (r"(\d{4})", "year", int),
    "YY": (r"(\d{2})", "year", lambda word: 2000 + int(word)),
    "MMMM": (rf"({'|'.join(_MONTHS)})", "month", lambda word: _MONTHS.index(word.lower()) + 1),
    "MMM": (rf"({'|'.join(name[:3] for name in _MONTHS)})", "month", lambda word: [m[:3] for m in _MONTHS].index(word.lower()) + 1),
    "MM": (r"(\d{2})", "month", int),
    "M": (r"(\d{1,2})", "month", int),
    "DD": (r"(\d{2})", "day", int),
    "D": (r"(\d{1,2})", "day", int),
    "HH": (r"(\d{2})", "hour", int),
    "H": (r"(\d{1,2})", "hour", int),
    "mm": (r"(\d{2})", "minute", int),
    "m": (r"(\d{1,2})", "minute", int),
    "ss": (r"(\d{2})", "second", int),
    "s": (r"(\d{1,2})", "second", int),
    "SSS": (r"(\d{3})", "microsecond", lambda word: 1000 * int(word)),
}
_STAMPS = {"X": 1, "x": 1000}  # a number of seconds, or of milliseconds, since 1970
_RUN = re.compile(r"([A-Za-z])\1*|[^A-Za-z]")
_ANY_DAY = {"year": 2000, "month": 1, "day": 1}
_LAST_YEAR = 9000
_LENGTH = re.compile(r"(\d{1,9}(?:\.\d{1,9})?)(ms|[smhdwMy])", re.ASCII)
_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 7 * 86400}


@dataclass(frozen=True)
class Dates:
    read: Callable[[str], datetime | None]
    dated: bool  # whether they name a day, not only a time


def dates_as(form: str) -> Dates | None:
    """None when the format holds letters that are not read."""
    if form in _STAMPS:
        return Dates(lambda word: _from_stamp(word, _STAMPS[form]), True)
    runs = [m.group() for m in _RUN.finditer(form)]
    known = [_PARTS[run] for run in runs if run in _PARTS]
    kinds = [kind for _pattern, kind, _value in known]
    if not kinds or len(set(kinds)) < len(kinds) or any(run.isalpha() and run not in _PARTS and run != "T" for run in runs):
        return None
    pattern = re.compile("".join(_PARTS[run][0] if run in _PARTS else re.escape(run) for run in runs), re.IGNORECASE | re.ASCII)

    def read(word: str) -> datetime | None:
        m = pattern.fullmatch(word)
        try:
            return m and datetime(**{**_ANY_DAY, **{kind: value(part) for (_, kind, value), part in zip(known, m.groups())}})
        except ValueError:  # the 31st of February
            return None

    return Dates(read, not {"month", "day"}.isdisjoint(kinds) or "year" in kinds)


def _from_stamp(word: str, parts: int) -> datetime | None:
    if not re.fullmatch(r"\d{1,14}", word, re.ASCII):
        return None
    seconds = int(word) / parts
    return datetime(1970, 1, 1) + timedelta(seconds=seconds) if seconds < (_LAST_YEAR - 1970) * 365 * _UNITS["d"] else None


def is_length(word: str) -> bool:
    return _LENGTH.fullmatch(word) is not None


def later(start: datetime, length: str) -> datetime | None:
    """None when it is no length, or ends in a year too far."""
    m = _LENGTH.fullmatch(length)
    if m is None:
        return None
    count, unit = float(m[1]), m[2]
    try:
        end = _months_later(start, round(count * (12 if unit == "y" else 1))) if unit in "My" else start + timedelta(seconds=count * _UNITS[unit])
    except (ValueError, OverflowError):
        return None
    return end if end.year <= _LAST_YEAR else None


def _months_later(start: datetime, months: int) -> datetime:
    years, month = divmod(start.month - 1 + months, 12)
    year = start.year + years
    if year > _LAST_YEAR:
        raise ValueError
    return start.replace(year=year, month=month + 1, day=min(start.day, calendar.monthrange(year, month + 1)[1]))
