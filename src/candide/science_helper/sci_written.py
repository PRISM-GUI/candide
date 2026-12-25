"""Times written as text: ISO 8601, with "_" or " " for its T, by the day of the year too. Only the standard library and numpy."""

import re

_WRITTEN = re.compile(
    r"(?P<year>\d{4})(?:[-/](?P<month>\d{1,2})[-/](?P<day>\d{1,2})|-(?P<days>\d{3})|(?P<packed>\d{4})(?=T))"
    r"(?:(?:T| +|_)(?P<hour>\d{1,2}):?(?P<minute>\d\d)(?::?(?P<second>\d\d)(?:[.,](?P<part>\d+))?)?)?"
    r"\s*(?P<zone>Z|UTC|GMT|[+-]\d{1,2}(?::?\d\d)?)?"
)
_NO_YEARS = ("0000", "9999")  # what files write where no time is known
_MOST_OTHER = 0.5  # of the texts, those that may be words for "none"


class Written:
    """In the place of a sci_base.Since."""

    guess = ""


def are_times(words):
    """Whether these texts, some of a variable's, are times; empty ones do not count."""
    there = [word for word in words if word.strip()]
    others = sum(_WRITTEN.fullmatch(word.strip()) is None for word in there)
    return bool(there) and others <= _MOST_OTHER * len(there) and others < len(there)


def seconds_of(words):
    """Seconds since 1970, nan for what is no time. One without a zone is taken for UTC."""
    import numpy as np

    read = [_read(word.strip()) for word in words]
    shifts = np.array([shift for _date, shift in read], dtype="float64")
    times = _dates([date for date, _shift in read])
    seconds = times.astype("int64") / 1e6 + shifts
    seconds[np.isnat(times)] = np.nan
    return seconds


def zone_seconds(zone):
    """How far east of Greenwich: +5400 for "+01:30"."""
    if not zone or zone[0] not in "+-":
        return 0
    digits = zone[1:].replace(":", "")
    hours, minutes = (digits[:-2], digits[-2:]) if len(digits) > 2 else (digits, 0)
    return (int(hours) * 3600 + int(minutes) * 60) * (-1 if zone[0] == "-" else 1)


def _read(word):
    """A date as numpy reads it, and the seconds to add."""
    said = _WRITTEN.fullmatch(word)
    if said is None or said["year"] in _NO_YEARS:
        return "NaT", 0
    month, day = (said["packed"][:2], said["packed"][2:]) if said["packed"] else (said["month"] or "1", said["day"] or "1")
    is_leap = said["second"] == "60"
    date = "%s-%02d-%02dT%02d:%s:%s.%s" % (
        said["year"], int(month), int(day), int(said["hour"] or 0), said["minute"] or "00", "59" if is_leap else said["second"] or "00", (said["part"] or "0")[:6],
    )
    return date, int(is_leap) + 86400 * (int(said["days"] or 1) - 1) - zone_seconds(said["zone"])


def _dates(texts):
    import numpy as np

    try:
        return np.array(texts, dtype="datetime64[us]")
    except ValueError:  # one of them is no day: February 30th
        return np.array([_date(each) for each in texts], dtype="datetime64[us]")


def _date(text):
    import numpy as np

    try:
        return np.datetime64(text, "us")
    except ValueError:
        return np.datetime64("NaT", "us")
