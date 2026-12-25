"""What every kind of file read by read_science.py offers, and how times are recognised. Only the standard library and numpy."""

import re

from sci_written import Written, are_times, seconds_of, zone_seconds

MOST_VARIABLES = 5000
_LOOKED_AT = 1000  # of a variable's texts, to know whether they are times
_LONGEST = 400
_YEAR_0, _YEAR_2000, _JULIAN = -62167219200.0, 946727935.816, -210866760000.0  # starts of counts, in seconds since 1970
_MODIFIED_JULIAN = -3506716800.0
_PLAUSIBLE = (1e8, 4102444800.0)  # 1973 to 2100: below, seconds of a day or of a mission are taken for no date
_STEPS = {"day": 86400.0, "hour": 3600.0, "min": 60.0, "milli": 1e-3, "ms": 1e-3, "micro": 1e-6, "us": 1e-6, "nano": 1e-9, "ns": 1e-9, "sec": 1.0, "s": 1.0}
_PLAIN = {
    **dict.fromkeys(("s", "sec", "secs", "second", "seconds"), 1.0), **dict.fromkeys(("ms", "msec", "milliseconds"), 1e-3),
    **dict.fromkeys(("us", "microseconds"), 1e-6), **dict.fromkeys(("ns", "nanoseconds"), 1e-9),
}
_NAMED_TIME = r"time|epoch|unix|date|utc|(^|[/_.])t$"
# For a count without a unit: the names it is believed with, its step, its start, and what is said of it.
_GUESSES = (
    (r"tt2000", 1e-9, _YEAR_2000, "nanoseconds since 2000"),
    (r"mjd", 86400.0, _MODIFIED_JULIAN, "modified Julian days"),
    (r"julian|(^|[/_.])jd", 86400.0, _JULIAN, "Julian days"),
    (_NAMED_TIME, 1.0, 0.0, "seconds since 1970"),
    (_NAMED_TIME, 1e-3, 0.0, "milliseconds since 1970"),
    (_NAMED_TIME, 1e-6, 0.0, "microseconds since 1970"),
    (_NAMED_TIME, 1e-9, 0.0, "nanoseconds since 1970"),
    (_NAMED_TIME, 1e-3, _YEAR_0, "milliseconds since the year 0"),
)


class Refused(Exception):
    """Why nothing is read, for the user."""


class Since:
    """How a count becomes seconds since 1970; `guess` says it in words when the file does not."""

    def __init__(self, step, start, guess=""):
        self.step, self.start, self.guess = step, start, guess


class Reader:
    """A file: its variables, by name. A kind of file gives names, about, shape, type, values, attributes and dimension."""

    x_is_last = True  # of a picture's axes; a FITS file's is the first

    def __init__(self):
        self._sinces = {}

    def attributes(self, name):
        return {}

    def dimension(self, name, number):
        """What the file calls this axis, and the variable that says where its cells are, if any."""
        return "", None

    def attribute(self, name, asked):
        attributes = self.attributes(name)
        named = spelled(attributes, asked)
        return None if named is None else plain(attributes[named])

    def is_number(self, name):
        return self.kind(name) in "iufb"

    def words(self, name, start=None, stop=None):
        import numpy as np

        return [text(word) for word in np.asarray(self.values(name, start, stop)).ravel().tolist()]

    def cells(self, name):
        """Its shape; of texts kept as rows of letters, that of the texts."""
        return self.shape(name)

    def axis(self, name, number):
        said = self.attribute(name, "DEPEND_%d" % number)
        return said if isinstance(said, str) and said in self.names() else self.dimension(name, number)[1]

    def is_time(self, name):
        return self.since(name) is not None

    def guess(self, name):
        since = self.since(name)
        return since.guess if since else ""

    def seconds(self, name):
        import numpy as np

        if isinstance(self.since(name), Written):
            return self._written_seconds(name)
        since, (scale, zero) = self.since(name), self.scaled(name)
        return (np.asarray(self.values(name), dtype="float64").ravel() * scale + zero) * since.step + since.start

    def scaled(self, name):
        """What the numbers are to be multiplied by, and what is added then."""
        said = self.attribute(name, "scale_factor"), self.attribute(name, "add_offset")
        return tuple(each if isinstance(each, (int, float)) else otherwise for each, otherwise in zip(said, (1.0, 0.0)))

    def since(self, name):
        if name not in self._sinces:
            self._sinces[name] = self._find_since(name)
        return self._sinces[name]

    def _written_seconds(self, name):
        import numpy as np

        words = self.words(name)
        missing = {self.attribute(name, each) for each in ("FILLVAL", "_FillValue", "missing_value")} & set(words)
        return np.where([word in missing for word in words], np.nan, seconds_of(words))

    def _find_since(self, name):
        if self.kind(name) in "OSU":
            return Written() if self.cells(name) and 0 not in self.shape(name) and are_times(self.words(name, 0, _LOOKED_AT)) else None
        unit = text(self.attribute(name, "units") or self.attribute(name, "unit"))
        return said_since(unit) or self._likely(name, unit.lower())

    def _likely(self, name, unit):
        """Without a start: the one that gives plausible years, for a count that never falls."""
        import numpy as np

        shape, step = self.shape(name), _PLAIN.get(unit)
        if (unit and step is None) or not shape or not shape[0] or shape != shape[:1] + (1,) * (len(shape) - 1) or self.kind(name) not in "iuf":
            return None
        likely = [each for each in _GUESSES if (each[1] == step if unit else re.search(each[0], name.lower()))]
        if not likely:
            return None
        count = np.asarray(self.values(name), dtype="float64").ravel()
        count = count[np.isfinite(count) & (np.abs(count) < 1e30)]
        if not len(count) or np.any(np.diff(count) < 0):
            return None
        for _name, step, start, said in likely:
            if _PLAUSIBLE[0] < count[0] * step + start and count[-1] * step + start < _PLAUSIBLE[1]:
                return Since(step, start, "" if unit else said)
        return None


def said_since(unit):
    """NetCDF's convention: "seconds since 1970-01-01"."""
    import numpy as np

    said = re.match(r"\s*(\w+) since (\d{1,4}-\d{1,2}-\d{1,2})[T ]*(?:(\d{1,2}:\d{1,2}(?::\d{1,2})?)(\.\d+)?\s*([+-]\d{1,2}(?::?\d\d)?)?)?", unit)
    step = next((step for start, step in _STEPS.items() if said and said[1].lower().startswith(start)), None)
    if step is None:
        return None
    year, *rest = said[2].split("-")
    day = "-".join([year.zfill(4)] + [part.zfill(2) for part in rest])
    hour = ":".join(part.zfill(2) for part in (said[3] or "0:0").split(":"))
    try:
        return Since(step, float(np.datetime64("%sT%s" % (day, hour), "s").astype("int64")) + float(said[4] or 0) - zone_seconds(said[5]))
    except ValueError:
        return None


def joined(letters):
    """The texts whose letters are the last axis."""
    return [text(b"".join(row)) for row in letters.reshape(-1, letters.shape[-1]).tolist()]


def spelled(attributes, asked):
    """`asked` as this file writes it: CATDESC is CatDesc in some."""
    return asked if asked in attributes else next((name for name in attributes if name.lower() == asked.lower()), None)


def plain(value):
    """An attribute as Python's own numbers, texts and lists; a list of one is what it holds."""
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)) and len(value) == 1:
        value = value[0]
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else value


def text(value):
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        value = " ".join(text(each) for each in value[:20])
    return " ".join(str(value).replace("\0", " ").split())[:_LONGEST]
