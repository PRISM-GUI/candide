"""Run inside a paused Python program, by its own Python (3.8 or later) and with none of Candide's code: writes a value as rows and
columns, for Candide to show. `write` never raises: what it returns begins with "done" or "error"."""

import csv
import itertools

MOST_ROWS = 2_000_000
MOST_COLUMNS = 1000


class _NoTable(Exception):
    """In words for the user."""


def write(value, path):
    try:
        return "done " + _write(value, path)
    except _NoTable as why:
        return f"error {why}"
    except Exception as error:
        return f"error {type(error).__name__}: {error}"


def _write(value, path):
    if hasattr(value, "to_frame") and not hasattr(value, "columns"):  # a Series
        value = value.to_frame()
    if hasattr(value, "write_csv") and hasattr(value, "columns"):  # polars
        value.head(MOST_ROWS).write_csv(path)
        return _cut(len(value))
    if hasattr(value, "to_csv") and hasattr(value, "columns"):  # pandas
        numbered = type(value.index).__name__ == "RangeIndex"
        value.iloc[:MOST_ROWS].to_csv(path, index=not numbered)
        return _cut(len(value))
    head, rows, count = _table(value)
    with open(path, "w", encoding="utf-8", newline="") as file:
        out = csv.writer(file)
        out.writerow(head)
        out.writerows(itertools.islice(rows, MOST_ROWS))
    return _cut(count)


def _cut(count):
    return f"the first {MOST_ROWS} rows of {count}" if count > MOST_ROWS else ""


def _table(value):
    """The names of the columns, the rows, and how many there are."""
    if hasattr(value, "detach") and hasattr(value, "cpu"):  # torch
        value = value.detach().cpu()
    if hasattr(value, "__array__"):
        return _of_array(value)
    if hasattr(value, "items"):
        return _of_dict(dict(value.items()))
    if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
        name = type(value).__name__
        raise _NoTable(f"{'an' if name[0] in 'aeiouAEIOU' else 'a'} {name} is no table")
    if hasattr(value, "__next__"):
        raise _NoTable("reading an iterator would take its values from the program")
    return _of_rows(list(value))


def _of_array(value):
    import numpy

    array = numpy.asarray(value)
    if hasattr(value, "mask") and hasattr(value, "filled"):
        array = numpy.where(numpy.ma.getmaskarray(value), None, value.data)
    if array.dtype.names:
        names = list(array.dtype.names)
        return names, (list(row) for row in array.ravel().tolist()), array.size
    if array.ndim == 0:
        raise _NoTable("it is one value")
    if array.ndim > 2:
        raise _NoTable(f"it has {array.ndim} axes {array.shape}: look at a part, as name[0]")
    if array.dtype.kind in "mM":
        array = array.astype(str)
    if array.ndim == 1:
        if array.dtype.kind == "c":
            return ["real", "imaginary"], zip(array.real.tolist(), array.imag.tolist()), array.size
        return ["value"], ([each] for each in _listed(array)), array.size
    if array.shape[1] > MOST_COLUMNS:
        raise _NoTable(f"it has {array.shape[1]} columns: look at a part, as name[:, :{MOST_COLUMNS}]")
    if array.dtype.kind == "c":
        array = abs(array)
    return [f"column {n}" for n in range(array.shape[1])], (_listed(array[n]) for n in range(array.shape[0])), array.shape[0]


def _listed(array):
    """A long one by parts: a list takes many times its memory."""
    return itertools.chain.from_iterable(array[at : at + 65536].tolist() for at in range(0, len(array), 65536))


def _of_dict(value):
    columns = [_column(each) for each in value.values()]
    lengths = {len(each) for each in columns if each is not None}
    if value and None not in columns and len(lengths) == 1:
        return list(value), zip(*columns), lengths.pop()
    if value and all(hasattr(each, "items") for each in value.values()):
        head, rows, count = _of_rows(list(value.values()))
        return ["key", *head], ([key, *row] for key, row in zip(value, rows)), count
    return ["key", "value"], value.items(), len(value)


def _column(value):
    """The values of one of a dict of columns, None for what is none."""
    if isinstance(value, (list, tuple)):
        return value
    if getattr(value, "ndim", 0) == 1 and hasattr(value, "tolist"):
        return value.astype(str).tolist() if getattr(getattr(value, "dtype", None), "kind", "") in "mM" and hasattr(value, "astype") else value.tolist()
    return None


def _of_rows(rows):
    first = next((row for row in rows if row is not None), None)
    if hasattr(first, "items"):
        head = list(dict.fromkeys(name for row in rows if row is not None for name in row))
        return head, ([row.get(name) if row is not None else None for name in head] for row in rows), len(rows)
    if isinstance(first, (list, tuple)) or getattr(first, "ndim", 0) == 1:
        width = max(len(row) for row in rows if row is not None)
        if width > MOST_COLUMNS:
            raise _NoTable(f"a row has {width} values: look at one, as name[0]")
        names = list(getattr(first, "_fields", ())) or [f"column {n}" for n in range(width)]
        return names, (list(row) + [None] * (width - len(row)) if row is not None else [None] * width for row in rows), len(rows)
    fields = list(getattr(first, "__dict__", ())) or [name for name in getattr(type(first), "__slots__", ()) if not name.startswith("__")]
    if fields and all(type(row) is type(first) for row in rows):  # objects of one class
        return fields, ([getattr(row, name, None) for name in fields] for row in rows), len(rows)
    return ["value"], ([row] for row in rows), len(rows)
