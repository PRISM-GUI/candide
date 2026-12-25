"""Reads a CDF, HDF5 or NetCDF 4 file for Candide's data page. A process of its own, in the project's Python
(`python -I read_science.py tell FILE`, `... give FILE VARIABLE`): what reads such files is written in C, and a damaged
file may end it. Only numpy and pycdfpp or h5py.

tell: {"variables": [{name, type, shape, unit, about, against, across, is_support}], "about": {name: text}}, as JSON.
give: a line of JSON {rows, columns, every, is_time, is_grid, is_log, labels, note, unit, x_unit, y_unit}, then doubles:
rows times, then of curves one after the other; of a grid, its columns levels, then its values row by row, as floats.
Both: {"missing": package} without the package that reads it, {"failed": why}.
"""

import json
import re
import sys

_MOST_LINE_ROWS = 100_000
_MOST_CELLS = 4_000_000
_MOST_LINES = 8  # columns drawn as a line each; more are a grid
_MOST_VARIABLES = 5000
_MOST_LABELS = 40
_LONGEST = 400
_UNITS = ("UNITS", "UNIT")
_YEAR_0, _YEAR_2100 = -62167219200.0, 4102444800.0  # in seconds since 1970
_STEPS = {"day": 86400.0, "hour": 3600.0, "min": 60.0, "sec": 1.0, "s": 1.0, "milli": 1e-3, "ms": 1e-3, "micro": 1e-6, "us": 1e-6, "nano": 1e-9, "ns": 1e-9}


class Refused(Exception):
    """Why nothing is read, for the user."""


class Cdf:
    package = "pycdfpp"

    def __init__(self, path):
        import pycdfpp

        self._reader = pycdfpp
        self._file = pycdfpp.load(path)
        self._names = [name for name, _variable in self._file.items()]
        times = ("CDF_EPOCH", "CDF_EPOCH16", "CDF_TIME_TT2000")
        self._times = {getattr(pycdfpp.DataType, name) for name in times}

    def names(self):
        return self._names

    def about(self):
        return {name: _text([each for each in attribute]) for name, attribute in self._file.attributes.items()}

    def attribute(self, name, asked):
        attributes = self._file[name].attributes
        named = _spelled(attributes, asked)
        if named is None:
            return None
        value = attributes[named].value
        return value[0] if isinstance(value, (list, tuple)) and len(value) == 1 else value

    def shape(self, name):
        return tuple(self._file[name].shape)

    def type(self, name):
        return self._file[name].type.name.replace("CDF_", "").lower()

    def is_time(self, name):
        return self._file[name].type in self._times

    def is_number(self, name):
        return "char" not in self.type(name)

    def values(self, name):
        return self._file[name].values

    def seconds(self, name, values):
        return _since_1970(self._reader.to_datetime64(self._file[name]))

    def axis(self, name, number):
        return self.attribute(name, "DEPEND_%d" % number)

    def words(self, name):
        return [str(word).strip() for word in _flat(self._file[name].values_encoded)]


class Hdf:
    package = "h5py"

    def __init__(self, path):
        import h5py

        self._library = h5py
        self._file = h5py.File(path, "r")
        self._names = []

        def keep(name, node):
            is_empty_scale = "not a netCDF variable" in str(getattr(node, "attrs", {}).get("NAME", ""))
            if isinstance(node, h5py.Dataset) and not is_empty_scale and len(self._names) < _MOST_VARIABLES:
                self._names.append(name)

        self._file.visititems(keep)

    def names(self):
        return self._names

    def about(self):
        return {name: _text(value) for name, value in self._file.attrs.items()}

    def attribute(self, name, asked):
        attributes = self._file[name].attrs
        named = _spelled(attributes, asked)
        value = None if named is None else attributes[named]
        if hasattr(value, "tolist"):
            value = value.tolist()
        value = value[0] if isinstance(value, (list, tuple)) and len(value) == 1 else value
        return value.decode("utf-8", "replace") if isinstance(value, bytes) else value

    def shape(self, name):
        return tuple(self._file[name].shape or ())

    def type(self, name):
        kind = self._file[name].dtype
        return "text" if kind.kind in "OSU" else str(kind)

    def is_time(self, name):
        return self._since(name) is not None

    def is_number(self, name):
        return self._file[name].dtype.kind in "iufb"

    def values(self, name):
        return self._file[name][()]

    def _since(self, name):
        """NetCDF's convention: "seconds since 1970-01-01"; seconds a unit and the start, in seconds since 1970. NASA's own
        files say "ms" alone, since the year 0 or 1970: told apart by what year the first one would be."""
        import numpy as np

        said = re.match(r"\s*(\w+) since (\d{4}-\d{1,2}-\d{1,2})[T ]?(\d{2}:\d{2}(?::\d{2})?)?", str(self.attribute(name, "units") or ""))
        step = next((step for start, step in _STEPS.items() if said and said[1].lower().startswith(start)), None)
        if step is None:
            return self._guessed(name)
        day = "-".join(part.zfill(2) for part in said[2].split("-"))
        try:
            return step, float(np.datetime64("%sT%s" % (day, said[3] or "00:00"), "s").astype("int64"))
        except ValueError:
            return None

    def _guessed(self, name):
        said, data = _text(_first(self, name, *_UNITS)).lower(), self._file[name]
        if said not in ("ms", "msec", "milliseconds") or not data.ndim or not data.shape[0] or data.dtype.kind not in "iuf":
            return None
        first = float(data[(0,) * data.ndim])
        return next(((1e-3, start) for start in (_YEAR_0, 0.0) if 0 < first * 1e-3 + start < _YEAR_2100 and first > 1e11), None)

    def seconds(self, name, values):
        step, start = self._since(name)
        return _numbers(self, name, values) * step + start

    def axis(self, name, number):
        said = self.attribute(name, "DEPEND_%d" % number)
        if isinstance(said, str) and said in self._file:
            return said
        dimensions = self._file[name].dims
        if number < len(dimensions):
            for scale in dimensions[number].values():
                if scale.name.lstrip("/") != name:
                    return scale.name.lstrip("/")
        return None

    def words(self, name):
        return [word.decode("utf-8", "replace") if isinstance(word, bytes) else str(word) for word in _flat(self._file[name][()])]


def main():
    try:
        with open(sys.argv[2], "rb") as file:
            head = file.read(8)
        kind = _kind(head)
        try:
            reader = kind(sys.argv[2])
        except ImportError as error:
            return _say({"missing": error.name or kind.package})
        if sys.argv[1] == "tell":
            _say(_told(reader))
        else:
            _give(reader, sys.argv[3])
    except Refused as error:
        _say({"failed": str(error)})
    except Exception as error:
        _say({"failed": "%s: %s" % (type(error).__name__, error)})


def _say(what):
    sys.stdout.buffer.write(json.dumps(what).encode() + b"\n")


def _kind(head):
    if head[:4] in (b"\xcd\xf3\x00\x01", b"\xcd\xf2\x60\x02", b"\x00\x00\xff\xff"):
        return Cdf
    if head == b"\x89HDF\r\n\x1a\n":
        return Hdf
    if head[:3] == b"CDF":
        raise Refused("NetCDF 3 is not read, only NetCDF 4")
    raise Refused("it is no CDF, HDF5 or NetCDF 4 file, or its first bytes are damaged")


def _told(reader):
    return {"variables": [_described(reader, name) for name in reader.names()[:_MOST_VARIABLES]], "about": reader.about()}


def _described(reader, name):
    known = set(reader.names())
    against, across = _axis(reader, name, 0, known), _axis(reader, name, 1, known)
    return {
        "name": name,
        "type": "time" if reader.is_time(name) else reader.type(name),
        "shape": list(reader.shape(name)),
        "unit": _unit(reader, name),
        "about": _text(_first(reader, name, "CATDESC", "long_name", "FIELDNAM", "description")),
        "against": against,
        "across": across,
        "is_support": reader.is_time(name) or str(reader.attribute(name, "VAR_TYPE") or "data").lower() != "data",
        "is_drawn": _is_series(reader, name),
    }


def _is_series(reader, name):
    shape = reader.shape(name)
    return reader.is_number(name) and not reader.is_time(name) and len(shape) > 0 and shape[0] > 1 and 0 not in shape


def _axis(reader, name, number, known):
    found = reader.axis(name, number)
    return found if isinstance(found, str) and found in known and found != name else ""


def _unit(reader, name):
    said = _text(_first(reader, name, *_UNITS))
    if not said and (pointer := reader.attribute(name, "UNIT_PTR")) in reader.names():
        return " ".join(reader.words(pointer)[:1])
    return said


def _spelled(attributes, asked):
    """`asked` as this file writes it: CATDESC is CatDesc in some."""
    return asked if asked in attributes else next((name for name in attributes if name.lower() == asked.lower()), None)


def _first(reader, name, *attributes):
    return next((value for each in attributes if (value := reader.attribute(name, each)) not in (None, "")), "")


def _text(value):
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, (list, tuple)):
        value = " ".join(_text(each) for each in value[:20])
    return " ".join(str(value).split())[:_LONGEST]


def _flat(values):
    import numpy as np

    return np.asarray(values).ravel().tolist()


def _since_1970(times):
    import numpy as np

    times = np.asarray(times).astype("datetime64[ns]")
    seconds = times.astype("int64") / 1e9
    seconds[np.isnat(times)] = np.nan
    return seconds


def _numbers(reader, name, values):
    """As doubles, what is missing or out of its valid range as nan."""
    import numpy as np

    numbers = np.array(values, dtype="float64")
    for each in ("FILLVAL", "_FillValue", "missing_value"):
        if isinstance(fill := reader.attribute(name, each), (int, float)):
            numbers[numbers == float(np.asarray(fill).astype(np.asarray(values).dtype))] = np.nan
    numbers[np.abs(numbers) >= 1e30] = np.nan
    for each, is_out in (("VALIDMIN", np.less), ("VALIDMAX", np.greater)):
        limit = reader.attribute(name, each)
        if isinstance(limit, (int, float)):
            with np.errstate(invalid="ignore"):
                numbers[is_out(numbers, limit)] = np.nan
    return numbers


def _give(reader, name):
    import numpy as np

    if name not in reader.names():
        raise Refused("it has no variable %s any more" % name)
    if not _is_series(reader, name):
        raise Refused("%s is no series of numbers" % name)
    known, notes = set(reader.names()), []
    values = _numbers(reader, name, reader.values(name))
    if values.ndim > 2:
        with np.errstate(all="ignore"):
            values = _mean(values, tuple(range(2, values.ndim)))
        notes.append("mean of the other axes")
    values = values.reshape(len(values), -1)
    against, across = _axis(reader, name, 0, known), _axis(reader, name, 1, known)
    x, is_time = _along(reader, against, len(values))
    is_grid = values.shape[1] > _MOST_LINES or values.shape[1] > 3 and bool(across) and reader.is_number(across)
    kept = np.flatnonzero(np.isfinite(x))
    kept = kept[np.concatenate(([True], np.diff(np.maximum.accumulate(x[kept])) > 0))] if len(kept) else kept
    if len(kept) < len(x):
        notes.append("%d rows without a time of their own left out" % (len(x) - len(kept)))
    most = max(1, _MOST_CELLS // values.shape[1]) if is_grid else _MOST_LINE_ROWS
    if not len(kept):
        raise Refused("none of its rows has a time")
    every = -(-len(kept) // most)
    if every > 1:
        notes.append("one row in %d" % every)
    kept = kept[::every]
    x, values = x[kept], values[kept]
    levels, y_unit = None, ""
    if is_grid:
        levels, order, y_unit = _levels(reader, across, values.shape[1])
        values = values[:, order]
    _say({
        "rows": len(x), "columns": values.shape[1], "every": every, "is_time": is_time, "is_grid": is_grid,
        "is_log": is_grid and str(reader.attribute(name, "SCALETYP") or "").lower().startswith("log"),
        "labels": _labels(reader, name, across, values.shape[1], known), "note": ", ".join(notes), "unit": _unit(reader, name),
        "x_unit": "" if is_time or not against else _unit(reader, against), "y_unit": y_unit,
        "x_name": against, "y_name": across,
    })
    for array, kind in ((x, "<f8"), *(((levels, "<f8"), (values, "<f4")) if is_grid else ((values.T, "<f8"),))):
        sys.stdout.buffer.write(np.ascontiguousarray(array, dtype=kind).tobytes())


def _mean(values, axes):
    """nanmean, without its warning where all is missing."""
    import numpy as np

    there = np.isfinite(values)
    count = there.sum(axis=axes)
    return np.where(count > 0, np.where(there, values, 0.0).sum(axis=axes) / np.maximum(count, 1), np.nan)


def _along(reader, name, count):
    """Where the rows are, and whether these are times: the row numbers when nothing says."""
    import numpy as np

    if name and reader.shape(name)[:1] == (count,) and len(reader.shape(name)) == 1:
        if reader.is_time(name):
            return np.asarray(reader.seconds(name, reader.values(name)), dtype="float64"), True
        if reader.is_number(name):
            return _numbers(reader, name, reader.values(name)), False
    return np.arange(count, dtype="float64"), False


def _levels(reader, name, count):
    """Where the columns are, rising, and the order that makes them so. Levels that change with time: those of the first
    row that has them all."""
    import numpy as np

    numbered = np.arange(count, dtype="float64"), np.arange(count), ""
    if not name or not reader.is_number(name) or reader.is_time(name):
        return numbered
    levels = _numbers(reader, name, reader.values(name))
    if not levels.size or levels.shape[-1] != count:
        return numbered
    rows = levels.reshape(-1, count)
    whole = rows[np.isfinite(rows).all(axis=1)]
    if not len(whole):
        return numbered
    order = np.argsort(whole[0], kind="stable")
    levels = whole[0][order]
    return (levels, order, _unit(reader, name)) if np.all(np.diff(levels) > 0) else numbered


def _labels(reader, name, across, count, known):
    """What the columns are called: by the file, else their numbers; none for many without a name."""
    pointer = reader.attribute(name, "LABL_PTR_1")
    for named in (pointer if isinstance(pointer, str) and pointer in known else "", across):
        if named and count <= _MOST_LABELS and not reader.is_number(named):
            words = [word.strip() for word in reader.words(named)]
            if len(words) == count:
                return words
    if count > _MOST_LINES:
        return []
    return [""] if count == 1 else [str(number + 1) for number in range(count)]


if __name__ == "__main__":
    main()
