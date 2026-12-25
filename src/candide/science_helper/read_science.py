"""Reads a CDF, HDF5, NetCDF or FITS file for Candide's data page. A process of its own, in the project's Python
(`python -I read_science.py tell FILE`, `... give FILE VARIABLE PICKED`): what reads such files is written in C, and a damaged
file may end it. Only numpy, and pycdfpp or h5py for their files.

tell: {"variables": [{name, type, shape, unit, about, against, across, is_support, is_drawn}], "about": {name: text}}, as JSON.
PICKED: {"along": axis, "up": axis, "at": {axis: index, or null for the mean}} as JSON, all optional: how more than two axes are drawn.
give: a line of JSON (see _give), then doubles: rows times, then of curves one after the other; of a grid, the columns + 1
edges of its columns, then its values row by row, as floats.
Both: {"missing": package} without the package that reads it, {"failed": why}.
"""

import json
import os
import re
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sci_base import Refused, text  # noqa: E402

_MOST_LINE_CELLS = 4_000_000
_MOST_CELLS = 4_000_000
_MOST_COLUMNS = 2000
_MOST_TURNED = 60_000_000  # cells read at once when the rows do not go along x
_BLOCK_CELLS = 8_000_000
_MOST_LINES = 8  # columns drawn as a line each; more are a grid
_MOST_LABELS = 40
_MOST_CHOICES = 400
_MOST_LEVELS = 512
_GAP = 5  # steps of its neighbours without a row: a hole in a spectrogram


def main():
    try:
        with open(sys.argv[2], "rb") as file:
            head = file.read(9)
        try:
            reader = _kind(head)(sys.argv[2])
        except ImportError as error:
            return _say({"missing": error.name})
        if sys.argv[1] == "tell":
            _say(_told(reader))
        else:
            _give(reader, sys.argv[3], json.loads(sys.argv[4]) if len(sys.argv) > 4 else {})
    except Refused as error:
        _say({"failed": str(error)})
    except MemoryError:
        _say({"failed": "it is too large for the memory there is"})
    except Exception as error:
        _say({"failed": "%s: %s" % (type(error).__name__, error)})


def _say(what):
    sys.stdout.buffer.write(json.dumps(what).encode() + b"\n")


def _kind(head):
    if head[:4] in (b"\xcd\xf3\x00\x01", b"\xcd\xf2\x60\x02", b"\x00\x00\xff\xff"):
        from sci_cdf import Cdf as kind
    elif head[:8] == b"\x89HDF\r\n\x1a\n":
        from sci_hdf import Hdf as kind
    elif head[:4] in (b"CDF\x01", b"CDF\x02", b"CDF\x05"):
        from sci_netcdf3 import NetCdf3 as kind
    elif head == b"SIMPLE  =" or head[:2] == b"\x1f\x8b":  # a .gz: Candide asks for a .fits.gz only
        from sci_fits import Fits as kind
    else:
        raise Refused("it is no CDF, HDF5, NetCDF or FITS file, or its first bytes are damaged")
    return kind


def _told(reader):
    return {"variables": [_described(reader, name) for name in reader.names()], "about": reader.about()}


def _described(reader, name):
    against, _guess = _against(reader, name)
    is_time, guess = reader.is_time(name), reader.guess(name)
    return {
        "name": name,
        "type": reader.type(name) if not is_time else "time?" if guess else "time",
        "shape": list(reader.shape(name)),
        "unit": _unit(reader, name),
        "about": text(_first(reader, name, "CATDESC", "long_name", "FIELDNAM", "description")).lstrip("- "),  # THEMIS indents with dashes
        "against": against,
        "across": _axis(reader, name, 1),
        "is_support": is_time or str(reader.attribute(name, "VAR_TYPE") or "data").lower() != "data",
        "is_drawn": _is_series(reader, name),
    }


def _is_series(reader, name):
    shape = reader.shape(name)
    return reader.is_number(name) and (not reader.is_time(name) or bool(reader.guess(name))) and len(shape) > 0 and (shape[0] > 1 or len(shape) > 2) and 0 not in shape


def _axis(reader, name, number):
    found = reader.axis(name, number)
    return found if isinstance(found, str) and found in reader.names() and found != name else ""


def _against(reader, name):
    """The variable its rows go along, and whether that is only likely, the file not saying so."""
    shape = reader.shape(name)
    if not shape:
        return "", False
    said = _axis(reader, name, 0)
    # THEMIS: DEPEND_0 is empty, to be computed; DEPEND_TIME holds the seconds.
    for each in (said, reader.attribute(name, "DEPEND_TIME")):
        if isinstance(each, str) and each in reader.names() and each != name and _length(reader, each) == shape[0]:
            return each, False
    if said or shape[0] < 2 or reader.is_time(name):
        return said, False
    group = name.rpartition("/")[0]
    likely = [each for each in _times(reader).get(shape[0], ()) if each != name]
    likely.sort(key=lambda each: (each.rpartition("/")[0] != group, bool(reader.guess(each))))
    return (likely[0], True) if likely else ("", False)


def _length(reader, name):
    """How many rows: 0 for what has columns too."""
    shape = reader.cells(name)
    return shape[0] if shape and shape == shape[:1] + (1,) * (len(shape) - 1) else 0


def _times(reader):
    if not hasattr(reader, "times"):
        reader.times = {}
        for name in reader.names():
            if (length := _length(reader, name)) and reader.is_time(name):
                reader.times.setdefault(length, []).append(name)
    return reader.times


def _unit(reader, name):
    said = text(_first(reader, name, "UNITS", "UNIT"))
    pointer = "" if said else reader.attribute(name, "UNIT_PTR")
    if isinstance(pointer, str) and pointer in reader.names():
        return " ".join(reader.words(pointer)[:1])
    return said


def _first(reader, name, *attributes):
    return next((value for each in attributes if (value := reader.attribute(name, each)) not in (None, "")), "")


def _numbers(reader, name, start=None, stop=None):
    """As doubles, what is missing or out of its valid range as nan."""
    import numpy as np

    values = np.asarray(reader.values(name, start, stop))
    numbers = values.astype("float64")
    for each in ("FILLVAL", "_FillValue", "missing_value"):
        if isinstance(fill := reader.attribute(name, each), (int, float)):
            numbers[numbers == float(np.asarray(fill).astype(values.dtype))] = np.nan
    numbers[np.abs(numbers) >= 1e30] = np.nan
    for each, is_out in (("VALIDMIN", np.less), ("VALIDMAX", np.greater)):
        limit = reader.attribute(name, each)
        if isinstance(limit, (int, float)) or isinstance(limit, list) and numbers.ndim and len(limit) == numbers.shape[-1]:
            with np.errstate(invalid="ignore"):
                numbers[is_out(numbers, limit)] = np.nan
    scale, zero = reader.scaled(name)
    return numbers if (scale, zero) == (1.0, 0.0) else numbers * scale + zero


class _Picked:
    """Which axis goes along x, which up, and the index of each other one: None for the mean."""

    def __init__(self, reader, name, picked):
        shape = reader.shape(name)
        self.places = [_axis(reader, name, number) for number in range(1, len(shape))]
        self.places.insert(0, _against(reader, name)[0])
        self.along = _asked_axis(picked.get("along"), len(shape), self._usual_along(reader, shape))
        self.up = _asked_axis(picked.get("up"), len(shape), None)
        if self.up in (None, self.along):
            self.up = self._usual_up(reader, len(shape))
        asked = picked.get("at") or {}
        self.at = {}
        for number in range(len(shape)):
            if number not in (self.along, self.up):
                index = asked.get(str(number), None if number and self._is_number(reader, number) else 0)
                self.at[number] = min(max(index, 0), shape[number] - 1) if isinstance(index, int) else None

    def _is_number(self, reader, number):
        place = self.places[number]
        return bool(place) and reader.is_number(place) and not reader.attribute(place, "LABL_PTR_1")

    def _usual_along(self, reader, shape):
        """The rows, but for a map: numbers on its last two axes, and no time, or a single one."""
        last = len(shape) - 1
        has_times = bool(self.places[0]) and reader.is_time(self.places[0])
        is_map = last > 0 and reader.x_is_last and self._is_number(reader, last) and self._is_number(reader, last - 1) and not has_times
        return last if shape[last] > _MOST_LINES and (is_map or last > 1 and shape[0] == 1) else 0

    def _usual_up(self, reader, count):
        """The energies when there are some, else the first axis that is left; but a map's next to last."""
        others = [number for number in range(count) if number != self.along]
        if self.along:
            return self.along - 1
        energies = [number for number in others if self.places[number] and _unit(reader, self.places[number]).lower().endswith("ev")]
        return (energies or others or [None])[0]


def _asked_axis(asked, count, otherwise):
    return asked if isinstance(asked, int) and 0 <= asked < count else otherwise


def _give(reader, name, asked):
    import numpy as np

    if name not in reader.names():
        raise Refused("it has no variable %s any more" % name)
    if not _is_series(reader, name):
        raise Refused("%s is no series of numbers" % name)
    picked, notes = _Picked(reader, name, asked), []
    values = _reduced(reader, name, picked)
    place = picked.places[picked.along]
    x, is_time = _along(reader, place, len(values))
    if not picked.along and place and _against(reader, name)[1]:
        notes.append("%s is likely its time: the file does not say" % place)
    if is_time and reader.guess(place):
        notes.append("%s is a guess: %s" % (place, reader.guess(place)))
    across = picked.places[picked.up] if picked.up is not None else ""
    columns = values.shape[1]
    labels = _words(reader, name, picked.up, columns)
    is_grid = columns > _MOST_LINES or columns > 3 and bool(across) and reader.is_number(across) and not labels
    if not is_grid and not labels:
        labels = [""] if columns == 1 else _levels_said(reader, across, columns) or [str(number + 1) for number in range(columns)]
    kept = np.flatnonzero(np.isfinite(x))
    if picked.along and len(kept) > 1 and x[kept[0]] > x[kept[-1]]:
        kept = kept[::-1]  # latitudes from the north
    kept = kept[np.concatenate(([True], np.diff(np.maximum.accumulate(x[kept])) > 0))] if len(kept) else kept
    if not len(kept):
        raise Refused("none of its rows has a time")
    if len(kept) < len(x):
        notes.append("%d rows without a time of their own left out" % (len(x) - len(kept)))
    levels, y_log = None, False
    if is_grid:
        if values.shape[1] > _MOST_COLUMNS and not across:
            step = -(-values.shape[1] // _MOST_COLUMNS)
            values = values[:, ::step]
            levels = np.arange(values.shape[1] + 1, dtype="float64") * step
            notes.append("one of its columns in %d" % step)
        else:
            values, levels, y_log, said = _on_levels(reader, across, values, 0 if picked.along else len(x))
            notes += said
    x, values = x[kept], values[kept]
    if values.size > (_MOST_CELLS if is_grid else _MOST_LINE_CELLS):
        x, values, said = _means(x, values) if is_grid else _extremes(x, values)
        notes.append(said)
    if is_grid and is_time:
        x, values = _with_holes(x, values)
    is_log = is_grid and str(reader.attribute(name, "SCALETYP") or "").lower().startswith("log")
    _say({
        "rows": len(x), "columns": values.shape[1], "is_time": is_time, "is_grid": is_grid, "is_log": is_log, "y_log": y_log,
        "labels": labels, "note": ". ".join(notes), "unit": _unit(reader, name),
        "x_unit": "" if is_time or not place else _unit(reader, place), "y_unit": _unit(reader, across) if across else "",
        "x_name": place or reader.dimension(name, picked.along)[0],
        "y_name": across or (reader.dimension(name, picked.up)[0] if picked.up is not None else ""),
        "along": picked.along, "up": picked.up, "at": picked.at, "axes": _axes(reader, name, picked),
    })
    for array, kind in ((x, "<f8"), *(((levels, "<f8"), (values, "<f4")) if is_grid else ((values.T, "<f8"),))):
        sys.stdout.buffer.write(np.ascontiguousarray(array, dtype=kind).tobytes())


def _extremes(x, values):
    """Of each few rows, those with the lowest and the highest value of a column: no spike is lost."""
    import numpy as np

    count, columns = values.shape
    among = -(-2 * columns * values.size // _MOST_LINE_CELLS)
    whole = count - count % among
    blocks = values[:whole].reshape(-1, among, columns)
    starts = np.arange(0, whole, among)[:, None]
    low = starts + np.argmin(np.where(np.isfinite(blocks), blocks, np.inf), axis=1)
    high = starts + np.argmax(np.where(np.isfinite(blocks), blocks, -np.inf), axis=1)
    kept = np.unique(np.concatenate((low.ravel(), high.ravel(), np.arange(whole, count))))
    return x[kept], values[kept], "the lowest and the highest of each %d rows" % among


def _means(x, values):
    import numpy as np

    count, columns = values.shape
    among = -(-values.size // _MOST_CELLS)
    whole = count - count % among
    means = [_mean(values[:whole].reshape(-1, among, columns), 1)]
    if whole < count:
        means.append(_mean(values[whole:], 0)[None, :])
    return x[::among], np.concatenate(means), "the mean of each %d rows" % among


def _reduced(reader, name, picked):
    """Its values as rows along x and columns up: read some rows at a time, the other axes left out as was picked."""
    import numpy as np

    shape = reader.shape(name)
    cells = 1
    for size in shape[1:]:
        cells *= size
    if picked.along:
        first = picked.at.get(0)
        if (cells if first is not None else cells * shape[0]) > _MOST_TURNED:
            raise Refused("%s is too large to be turned round" % name)
        blocks = [(first, first + 1) if first is not None else (0, shape[0])]
        at = {**picked.at, **({0: 0} if first is not None else {})}
    else:
        step, at = max(1, _BLOCK_CELLS // cells), picked.at
        blocks = [(start, start + step) for start in range(0, shape[0], step)]
    return np.concatenate([_flat(_numbers(reader, name, *block), picked, at) for block in blocks])


def _flat(values, picked, at):
    import numpy as np

    for number in sorted(at, reverse=True):
        values = np.take(values, at[number], axis=number) if at[number] is not None else _mean(values, number)
    if picked.up is None:
        return values.reshape(-1, 1)
    return values if picked.along < picked.up else values.T


def _mean(values, axis):
    """nanmean, without its warning where all is missing."""
    import numpy as np

    there = np.isfinite(values)
    count = there.sum(axis=axis)
    return np.where(count > 0, np.where(there, values, 0.0).sum(axis=axis) / np.maximum(count, 1), np.nan)


def _log10(values):
    import numpy as np

    with np.errstate(all="ignore"):
        return np.where(values > 0, np.log10(values), np.nan)


def _along(reader, name, count):
    """Where the rows are, and whether these are times: the row numbers when nothing says."""
    import numpy as np

    if name and _length(reader, name) == count:
        if reader.is_time(name):
            return np.asarray(reader.seconds(name), dtype="float64"), True
        if reader.is_number(name):
            return _numbers(reader, name).ravel(), False
    return np.arange(count, dtype="float64"), False


def _with_holes(x, values):
    """No row lasts over a gap: a row of nothing starts where the one before should have ended."""
    import numpy as np

    steps = np.diff(x)
    if len(steps) < 3:
        return x, values
    before, after = np.append(steps[1], steps[:-1]), np.append(steps[1:], steps[-2])
    usual = np.maximum(before, after)
    gaps = np.flatnonzero(steps > _GAP * usual)
    return np.insert(x, gaps + 1, x[gaps] + usual[gaps]), np.insert(values, gaps + 1, np.nan, axis=0)


def _on_levels(reader, name, values, rows):
    """The values by rising levels, the edges of these, whether they are powers of ten, and what is to be said. Levels that
    change from row to row are put on steps that are the same for all."""
    import numpy as np

    count = values.shape[1]
    numbered = values, np.arange(count + 1, dtype="float64"), False, []
    if not name or not reader.is_number(name) or reader.is_time(name):
        return numbered
    levels = _numbers(reader, name)
    if not levels.ndim or levels.shape[-1] != count or levels.ndim > 2 or levels.ndim == 2 and len(levels) != rows:
        return numbered
    if is_log := _is_log(reader, name, levels):
        levels = _log10(levels)
    if levels.ndim == 1:
        return _sorted_by(values, levels, is_log) or numbered
    tables, which = np.unique(np.where(np.isfinite(levels), levels, np.inf), axis=0, return_inverse=True)
    tables = np.where(np.isfinite(tables), tables, np.nan)
    if len(tables) == 1:
        return _sorted_by(values, tables[0], is_log) or numbered
    return _regridded(values, tables, which.ravel(), is_log) or numbered


def _is_log(reader, name, levels):
    import numpy as np

    if str(reader.attribute(name, "SCALETYP") or "").lower().startswith("log"):
        return bool(np.any(levels > 0))
    there = levels[np.isfinite(levels)]
    return _unit(reader, name).lower().endswith("ev") and len(there) > 0 and bool(0 < 20 * there.min() < there.max())


def _rising(levels):
    """The columns that have a level, by rising level, and the edges between them; nothing when two are the same."""
    import numpy as np

    order = np.argsort(levels, kind="stable")[: int(np.isfinite(levels).sum())]
    levels = levels[order]
    if len(levels) < 2 or not np.all(np.diff(levels) > 0):
        return None
    middles = (levels[1:] + levels[:-1]) / 2
    return order, np.concatenate(([2 * levels[0] - middles[0]], middles, [2 * levels[-1] - middles[-1]]))


def _sorted_by(values, levels, is_log):
    found = _rising(levels)
    return None if found is None else (values[:, found[0]], found[1], is_log, [])


def _regridded(values, tables, which, is_log):
    import numpy as np

    rising = [_rising(table) for table in tables]
    edges = [found[1] for found in rising if found is not None]
    if not edges:
        return None
    low, high = min(each[0] for each in edges), max(each[-1] for each in edges)
    steps = np.linspace(low, high, min(4 * values.shape[1], _MOST_LEVELS) + 1)
    middles, out = (steps[1:] + steps[:-1]) / 2, np.full((len(values), len(steps) - 1), np.nan)
    by_table = np.split(np.argsort(which, kind="stable"), np.cumsum(np.bincount(which, minlength=len(tables)))[:-1])
    for found, rows in zip(rising, by_table):
        if found is not None:
            order, its_edges = found
            inside = np.flatnonzero((middles >= its_edges[0]) & (middles < its_edges[-1]))
            out[rows[:, None], inside] = values[rows[:, None], order[np.searchsorted(its_edges, middles[inside], side="right") - 1]]
    return out, steps, is_log, ["Its levels change with time: each row at its own"]


def _axes(reader, name, picked):
    """What can be picked, for more than two axes: each one's name and what its cells are called."""
    shape = reader.shape(name)
    if len(shape) < 3:
        return []
    said = []
    for number, count in enumerate(shape):
        place = picked.places[number]
        labels = number and _words(reader, name, number, count) or _levels_said(reader, place, count) or _times_said(reader, place, count)
        step = -(-count // _MOST_CHOICES)
        cells = [[index, "%d: %s" % (index + 1, labels[index]) if labels and labels[index] else str(index + 1)] for index in range(0, count, step)]
        said.append({"name": place or reader.dimension(name, number)[0] or "axis %d" % (number + 1), "cells": cells})
    return said


def _levels_said(reader, place, count):
    """The numbers along an axis as words; those of the first row when they change."""
    import numpy as np

    if not place or not reader.is_number(place) or reader.is_time(place) or reader.shape(place)[-1:] != (count,):
        return []
    levels = _numbers(reader, place).reshape(-1, count)[0]
    return [("%.4g %s" % (level, _unit(reader, place))).strip() if np.isfinite(level) else "" for level in levels]


def _times_said(reader, place, count):
    import numpy as np

    if not place or not reader.is_time(place) or _length(reader, place) != count:
        return []
    seconds = np.asarray(reader.seconds(place))
    known = np.isfinite(seconds) & (np.abs(seconds) < 1e11)
    dates = np.where(known, seconds, 0).astype("int64").astype("datetime64[s]").astype(str)
    return [date.replace("T", " ") if is_known else "" for date, is_known in zip(dates.tolist(), known)]


def _words(reader, name, number, count):
    """What the file calls the cells of an axis, if it does."""
    if number is None:
        return []
    across = _axis(reader, name, number)
    pointers = [reader.attribute(name, "LABL_PTR_%d" % number), across, across and reader.attribute(across, "LABL_PTR_1")]
    for named in pointers if count <= _MOST_LABELS else ():
        if isinstance(named, str) and named in reader.names() and not reader.is_number(named) and not reader.is_time(named):
            words = [word.strip() for word in reader.words(named)]
            if len(words) == count:
                return words
    return []


if __name__ == "__main__":
    main()
