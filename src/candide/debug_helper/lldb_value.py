"""Run inside lldb, by its own Python and with none of Candide's code: writes a value of the paused program as rows and columns, for
Candide to show. `write` never raises: what it prints begins with "done" or "error"."""

import csv
import struct

import lldb

MOST_ROWS = 2_000_000
MOST_SLOW_ROWS = 20_000  # read one by one: each costs lldb a while
MOST_COLUMNS = 1000
_AT_ONCE = 1 << 20  # bytes
_LETTERS = {
    lldb.eBasicTypeBool: "B", lldb.eBasicTypeChar: "b", lldb.eBasicTypeSignedChar: "b", lldb.eBasicTypeUnsignedChar: "B",
    lldb.eBasicTypeShort: "h", lldb.eBasicTypeUnsignedShort: "H", lldb.eBasicTypeInt: "i", lldb.eBasicTypeUnsignedInt: "I",
    lldb.eBasicTypeLong: "l", lldb.eBasicTypeUnsignedLong: "L", lldb.eBasicTypeLongLong: "q", lldb.eBasicTypeUnsignedLongLong: "Q",
    lldb.eBasicTypeFloat: "f", lldb.eBasicTypeDouble: "d",
}  # fmt: skip


def write(expression, path):
    try:
        print("done " + _write(_found(expression), path))
    except Exception as error:
        print(f"error {error}")


def _found(expression):
    frame = lldb.debugger.GetSelectedTarget().GetProcess().GetSelectedThread().GetSelectedFrame()
    value = frame.GetValueForVariablePath(expression)
    if not value.IsValid() or value.GetError().Fail():
        value = frame.EvaluateExpression(expression)
    if value.GetError().Fail():
        raise ValueError((value.GetError().GetCString() or "lldb cannot read it").strip().replace("\n", " "))
    kind = value.GetType().GetCanonicalType()
    if kind.IsReferenceType():
        value = value.Dereference()
    if value.GetNumChildren() == 1 and value.GetTypeName().startswith("std::array<") and value.GetChildAtIndex(0).GetType().IsArrayType():
        return value.GetChildAtIndex(0)  # GCC's library, for which lldb has no special view
    if kind.IsPointerType():
        raise ValueError("it is a pointer, which does not say how many values there are: look at the array it is in")
    return value


def _write(value, path):
    count = value.GetNumChildren()
    first = value.GetChildAtIndex(0) if count else None
    if first is not None and not (first.GetName() or "").startswith("["):
        raise ValueError(f"a {value.GetTypeName()} is no list of values")
    if first is None and not _may_be_empty(value):
        raise ValueError(f"it is one value: {_said(value)}")
    numbers = _block(value, first, count)
    head, rows = (["value"], ([each] for each in numbers)) if numbers is not None else _table(value, first, count)
    written = 0
    with open(path, "w", encoding="utf-8", newline="") as file:
        out = csv.writer(file)
        out.writerow(head)
        for row in rows:
            out.writerow(row)
            written += 1
    return f"the first {written} rows of {count}" if written < count else ""


def _may_be_empty(value):
    return value.GetType().GetCanonicalType().IsArrayType() or value.IsSynthetic()


def _block(value, first, count):
    """The numbers one after the other in the memory, read at once; None for what is something else."""
    letter = _LETTERS.get(first.GetType().GetCanonicalType().GetBasicType()) if first is not None else None
    start = first.GetLoadAddress() if first is not None else lldb.LLDB_INVALID_ADDRESS
    if letter is None or start == lldb.LLDB_INVALID_ADDRESS:
        return None
    size = first.GetByteSize()
    for at in {1, count - 1} - {0}:  # a deque or a list has its values here and there
        if at < count and value.GetChildAtIndex(at).GetLoadAddress() != start + at * size:
            return None
    if letter in "lL":  # 4 bytes on Windows, 8 elsewhere
        letter = {4: "i", 8: "q"}[size] if letter == "l" else {4: "I", 8: "Q"}[size]
    return _numbers(value.GetProcess(), start, min(count, MOST_ROWS), letter, size)


def _numbers(process, start, count, letter, size):
    order = ">" if process.GetByteOrder() == lldb.eByteOrderBig else "<"
    step = _AT_ONCE // size
    for at in range(0, count, step):
        many = min(step, count - at)
        failed = lldb.SBError()
        data = process.ReadMemory(start + at * size, many * size, failed)
        if failed.Fail():
            raise ValueError(failed.GetCString())
        yield from struct.unpack(f"{order}{many}{letter}", data)


def _table(value, first, count):
    """The names of the columns, by what the first row is made of, and the rows."""
    rows = [value.GetChildAtIndex(at) for at in range(min(count, MOST_SLOW_ROWS))]
    parts = _parts(first)
    if not parts:
        return ["value"], ([_said(row)] for row in rows)
    names = [part.GetName() or "" for part in parts]
    numbered = all(name.startswith("[") for name in names)
    head = [f"column {n}" for n in range(len(names))] if numbered else names
    if head == ["first", "second"]:  # of a map
        head = ["key", "value"]
    return head, ([_said(part) for part in _parts(row)[: len(head)]] for row in rows)


def _parts(value):
    if value is None or value.GetSummary():  # a string is no list of letters here
        kind = value.GetType().GetCanonicalType() if value is not None else None
        if kind is None or not value.IsSynthetic() or "basic_string" in (kind.GetName() or ""):
            return []
    return [value.GetChildAtIndex(at) for at in range(min(value.GetNumChildren(), MOST_COLUMNS))]


def _said(value):
    text = value.GetSummary() or value.GetValue() or ""
    return text[1:-1].replace('\\"', '"') if len(text) > 1 and text[0] == text[-1] == '"' else text
