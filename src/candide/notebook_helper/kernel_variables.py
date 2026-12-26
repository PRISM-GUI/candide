"""Run inside a notebook's or a script's Python kernel, by its own Python (3.8 or later) and with none of Candide's code: says what the kernel has in
memory. `variables` answers with JSON: a list of {"name", "type", "size", "value", "opens"}, `opens` when it can be read as a table.

It runs after each cell, so it is quick, and runs nothing of the user's: the `__repr__`, the `__len__` or a property of an unknown class could start
a long computation. Such a value has its type only."""

import collections
import datetime
import decimal
import fractions
import json
import pathlib
import sys
import types
import uuid

_MOST = 1000
_LONGEST = 120  # letters of a value
_FIRST = 8  # of what a list has
_MOST_COMPARED = 1_000_000  # values of an array, for its least and its greatest
_HIDDEN = (types.ModuleType, types.FunctionType, types.BuiltinFunctionType, type)
_PLAIN = (datetime.date, datetime.time, datetime.timedelta, decimal.Decimal, fractions.Fraction, pathlib.PurePath, uuid.UUID)
_LISTS = (list, tuple, set, frozenset, collections.deque)
_SHAPED = ("numpy", "pandas", "polars", "torch", "xarray", "speasy")  # their `shape` is at hand


def variables(shell):
    names, own = shell.user_ns, shell.user_ns_hidden
    shown = [name for name in list(names) if isinstance(name, str) and not name.startswith("_") and names[name] is not own.get(name, _MOST)]
    return json.dumps([dict(_said(names[name]), name=name) for name in shown if not issubclass(type(names[name]), _HIDDEN)][:_MOST])


def _said(value):
    kind = type(value)
    size, text, opens = "", "", False
    try:
        size, text, opens = _described(value, kind)
    except Exception:  # its type is enough
        pass
    return {"type": kind.__name__, "size": size, "value": _cut(text), "opens": opens}


def _described(value, kind):
    # `issubclass` and the methods of the plain class: an object may say that it is another, and compute to say it
    if issubclass(kind, (str, bytes, bytearray)):
        plain = next(each for each in (str, bytes, bytearray) if issubclass(kind, each))
        return "%d" % plain.__len__(value), repr(plain.__getitem__(value, slice(0, _LONGEST))), False
    if issubclass(kind, dict):
        count = dict.__len__(value)
        first = ["%s: %s" % (_short(key), _short(each)) for key, each in _some(dict.items(value))]
        return "%d" % count, "{%s}" % _joined(first, count), count > 0
    for plain in _LISTS:
        if issubclass(kind, plain):
            count = plain.__len__(value)
            around = "(%s)" if plain is tuple else "{%s}" if plain in (set, frozenset) else "[%s]"
            return "%d" % count, around % _joined([_short(each) for each in _some(plain.__iter__(value))], count), count > 0
    if kind.__module__.partition(".")[0] in _SHAPED:
        return _of_array(value, kind)
    return "", _short(value) if _is_plain(kind) else "", hasattr(kind, "__array__")


def _some(values):
    return [each for each, _ in zip(values, range(_FIRST))]


def _joined(first, count):
    return ", ".join(first + ["\u2026"] * (count > len(first)))


def _is_plain(kind):
    return kind in (type(None), bool, int, float, complex) or issubclass(kind, _PLAIN) and kind.__module__ in ("datetime", "decimal", "fractions", "pathlib", "pathlib._local", "uuid")


def _short(value):
    kind = type(value)
    if kind in (str, bytes):
        return repr(value[:40]) + "\u2026" * (len(value) > 40)
    if kind is int and value.bit_length() > 256:
        return "an integer of %d bits" % value.bit_length()  # Python refuses to write one of 4,300 digits
    if kind in (float, complex) or kind is int or value is None or kind is bool:
        return repr(value)
    if _is_plain(kind):
        return str(value)
    return "<%s>" % kind.__name__


def _of_array(value, kind):
    shape = tuple(getattr(value, "shape", None) or ())
    if not shape:
        return "", str(value) if issubclass(kind, getattr(sys.modules.get("numpy"), "generic", ())) else "", False
    size = " \u00d7 ".join("%s" % each for each in shape)
    if hasattr(kind, "columns"):
        columns = [str(each) for each in list(value.columns)[: _FIRST * 2]]
        return size, _joined(columns, shape[1]), shape[0] > 0
    held = str(getattr(value, "dtype", ""))
    named = getattr(value, "dims", None)
    if isinstance(named, tuple):
        held += " (%s)" % ", ".join(map(str, named))
    return size, held + _range(value, kind), len(shape) <= 2 and 0 not in shape


def _range(value, kind):
    """Of a plain array of numbers: another may read a file for it."""
    numpy = sys.modules.get("numpy")
    if numpy is None or kind is not numpy.ndarray or value.dtype.kind not in "iuf" or not 0 < value.size <= _MOST_COMPARED:
        return ""
    if value.ndim == 1 and value.size <= _FIRST:
        return ": " + ", ".join("%.6g" % each for each in value)
    return ", %.6g to %.6g" % (numpy.fmin.reduce(value, axis=None), numpy.fmax.reduce(value, axis=None))


def _cut(text):
    text = " ".join(text.split("\n"))
    return text if len(text) <= _LONGEST else text[: _LONGEST - 1] + "\u2026"
