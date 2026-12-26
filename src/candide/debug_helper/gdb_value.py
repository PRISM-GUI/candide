"""Run inside gdb, by its own Python and with none of Candide's code: writes a value of the paused program as rows and columns, for
Candide to show. `write` never raises: what it prints begins with "done" or "error"."""

import contextlib
import csv
import itertools
import struct

import gdb

MOST_ROWS = 2_000_000
MOST_SLOW_ROWS = 50_000  # read one by one: each costs gdb a while
MOST_COLUMNS = 1000
_FLOATS = {4: "f", 8: "d"}
_INTEGERS = {1: "b", 2: "h", 4: "i", 8: "q"}
_AT_ONCE = 1 << 20  # bytes


_READS_ONLY = ("may-write-registers", "may-write-memory", "may-call-functions")


def write(expression, path, reads_only=False):
    """`reads_only`: gdb itself refuses to change anything, as it does for what is under the pointer."""
    try:
        with contextlib.ExitStack() as locks:
            for name in _READS_ONLY if reads_only else ():
                lock = gdb.with_parameter(name, False)
                lock.__enter__()  # enter_context is not in the Python 3.8 of some makers' gdb
                locks.push(lock)
            said = _write(_plain(gdb.parse_and_eval(expression)), path)
        print("done " + said)
    except Exception as error:
        print(f"error {error}")


def _write(value, path):
    if (count := _array_length(value)) is not None:
        lowest = value.type.strip_typedefs().range()[0]
        rows, most = _of_block(value[lowest], count) if count and _is_whole(value, lowest, count) else None, MOST_ROWS
        if rows is None:
            rows, most = (value[lowest + n] for n in range(count)), MOST_SLOW_ROWS
    else:
        rows, count, most = _of_printer(value)
    head, rows = _as_table(rows)
    written = 0
    with open(path, "w", encoding="utf-8", newline="") as file:
        out = csv.writer(file)
        out.writerow(head)
        for row in itertools.islice(rows, most):
            out.writerow(row)
            written += 1
    if count is None:
        return f"the first {written} rows" if written == most else ""
    return f"the first {written} rows of {count}" if written < count else ""


def _plain(value):
    if value.type.code in (gdb.TYPE_CODE_REF, gdb.TYPE_CODE_RVALUE_REF):
        value = value.referenced_value()
    value = _inside(value)
    if value.type.strip_typedefs().code == gdb.TYPE_CODE_PTR and gdb.default_visualizer(value) is None:
        raise ValueError("it is a pointer, which does not say how many values there are: add *name@100 to the watches and look at that")
    return value


def _inside(value):
    """std::array is a structure around an array, and has no printer in some versions."""
    kind = value.type.strip_typedefs()
    if kind.code == gdb.TYPE_CODE_STRUCT and str(kind).startswith("std::array<") and len(kind.fields()) == 1:
        return value[kind.fields()[0]]
    return value


def _array_length(value):
    kind = value.type.strip_typedefs()
    if kind.code != gdb.TYPE_CODE_ARRAY:
        return None
    low, high = kind.range()
    return max(0, high - low + 1)


def _is_whole(value, lowest, count):
    """A part of an array, `a(::2)` in Fortran, has its values further apart than their size."""
    first = value[lowest]
    if first.address is None:
        return False
    return all(int(value[lowest + n].address) == int(first.address) + n * int(first.type.sizeof) for n in {1, count - 1} if 0 < n < count)


def _of_block(first, count):
    """The numbers one after the other in the memory, read at once; None for what is something else."""
    if first is None or first.address is None or (letter := _letter(first.type)) is None:
        return None
    return _numbers(int(first.address), count, letter, int(first.type.sizeof))


def _letter(kind):
    """For struct."""
    kind = kind.strip_typedefs()
    if kind.code == gdb.TYPE_CODE_FLT:
        return _FLOATS.get(int(kind.sizeof))
    if kind.code in (gdb.TYPE_CODE_INT, gdb.TYPE_CODE_CHAR, gdb.TYPE_CODE_BOOL):
        letter = _INTEGERS.get(int(kind.sizeof))
        return letter if letter is None or kind.is_signed else letter.upper()
    return None


def _numbers(address, count, letter, size):
    order = ">" if "big" in gdb.execute("show endian", to_string=True) else "<"
    memory, step = gdb.selected_inferior(), _AT_ONCE // size
    for at in range(0, count, step):
        many = min(step, count - at)
        yield from struct.unpack(f"{order}{many}{letter}", bytes(memory.read_memory(address + at * size, many * size)))


def _of_printer(value):
    """What gdb's own printers tell: the standard library's containers, Eigen's, Qt's... : its rows, how many, and how many to read."""
    printer = gdb.default_visualizer(value)
    if printer is None or not hasattr(printer, "children"):
        raise ValueError(f"a {value.type} is no list of values")
    hint = printer.display_hint() if hasattr(printer, "display_hint") else None
    children = printer.children()
    if hint == "map":
        pairs = zip(*[(each for _name, each in children)] * 2)
        return ({"key": key, "value": of_it} for key, of_it in pairs), None, MOST_SLOW_ROWS
    head = list(itertools.islice(children, 2))
    if hint != "array" and not all(str(name).startswith("[") for name, _value in head):
        raise ValueError(f"a {value.type} is no list of values")
    values = [each for _name, each in head]
    count = _length_of_vector(value)
    if count and (numbers := _of_block(value["_M_impl"]["_M_start"].dereference(), count)) is not None:
        return numbers, count, MOST_ROWS
    return itertools.chain(values, (each for _name, each in children)), count, MOST_SLOW_ROWS


def _length_of_vector(value):
    """std::vector's, from its own ends; the others are counted as they are read."""
    try:
        first, end = value["_M_impl"]["_M_start"], value["_M_impl"]["_M_finish"]
        return int(end - first) if first.type.strip_typedefs().code == gdb.TYPE_CODE_PTR else None
    except (gdb.error, ValueError):
        return None


def _as_table(rows):
    """The names of the columns, by what the first row is made of, and the rows as text and numbers."""
    rows = iter(rows)
    first = next(rows, None)
    if first is None:
        return ["value"], iter(())
    rows = itertools.chain([first], rows)
    if isinstance(first, dict):
        return list(first), ([_said(each) for each in row.values()] for row in rows)
    if not isinstance(first, gdb.Value):
        return ["value"], ([row] for row in rows)
    if (inside := _values_in(first)) is not None:
        width = min(len(inside), MOST_COLUMNS)
        return [f"column {n}" for n in range(width)], ([_said(each) for each in (_values_in(row) or [])[:width]] for row in rows)
    fields = _fields(first)
    if fields:
        return fields, ([_said(row[name]) for name in fields] for row in rows)
    return ["value"], ([_said(row)] for row in rows)


def _values_in(value):
    """Of a row that is itself a list."""
    value = _inside(value)
    if (count := _array_length(value)) is not None:
        if value.type.strip_typedefs().target().strip_typedefs().code == gdb.TYPE_CODE_CHAR:
            return None
        low = value.type.strip_typedefs().range()[0]
        return [value[low + n] for n in range(min(count, MOST_COLUMNS))]
    printer = gdb.default_visualizer(value)
    if printer is None or not hasattr(printer, "children") or (hasattr(printer, "display_hint") and printer.display_hint() != "array"):
        return None
    return [each for _name, each in itertools.islice(printer.children(), MOST_COLUMNS)]


def _fields(value):
    kind = value.type.strip_typedefs()
    if kind.code != gdb.TYPE_CODE_STRUCT or gdb.default_visualizer(value) is not None:
        return []
    return [field.name for field in kind.fields() if field.name and not field.is_base_class and hasattr(field, "bitpos")]


def _said(value):
    if not isinstance(value, gdb.Value):
        return value
    kind = value.type.strip_typedefs()
    if kind.code == gdb.TYPE_CODE_FLT:
        return float(value)
    if kind.code == gdb.TYPE_CODE_INT:
        return int(value)
    text = value.format_string(max_elements=200)
    return text[1:-1].replace('\\"', '"') if len(text) > 1 and text[0] == text[-1] == '"' else text
