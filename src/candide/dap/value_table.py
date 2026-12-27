"""A value of a paused program as rows and columns. A debugger with Python inside writes it itself, at once (candide.debug_helper);
the others are asked for what they list, some thousand values. Waits for the answers: not for the UI thread."""

from __future__ import annotations

import csv
import dataclasses
import pathlib
import re
import time

from candide import debug_helper
from candide.core.debugger import MOST_LISTED, Variable, VariableSource

PATIENCE = 60  # seconds
_MOST_LISTED = 100_000  # of a debugger that gives a long array by parts
_MOST_ROWS = 300  # of rows asked one by one, each with columns
_HELPERS = pathlib.Path(debug_helper.__file__).parent
_CONSOLES = {"gdb": "python", "lldb": "`script"}  # lldb-dap takes what follows a ` for a command of lldb
_INDEX = re.compile(r"\[?\d+\]?")
_TWICE = re.compile(r"(\d+) = 0x[\da-f]+")  # delve says a byte so
_LENGTH = "len()"  # delve's first child of a map
_RANGE = re.compile(r"\[?\d+\s*(?:\.{2,3}|\u2026|-)\s*\d+\]?")  # js-debug lists a long array by parts


class NoHelper(Exception):
    """The debugger has no Python."""


def command(helper: str, expression: str, path: pathlib.Path, reads_only: bool = False) -> str:
    """What the debugger's console is told. `reads_only`: gdb's, for a board."""
    write = f"run_path({str(_HELPERS / f'{helper}_value.py')!r})['write']"
    if helper in _CONSOLES:
        return f"{_CONSOLES[helper]} import runpy; runpy.{write}({expression!r}, {str(path)!r}{', True' if reads_only else ''})"
    return f"__import__('runpy').{write}(({expression}), {str(path)!r})"


def answer(said: str) -> str:
    """What the helper says of the value; ValueError with why it wrote none, NoHelper when it did not run."""
    word, _, rest = said.strip().strip("'\"").partition(" ")
    if word != "done":
        raise ValueError(rest) if word == "error" else NoHelper(said.strip())
    return rest


def listed(source: VariableSource, expression: str, frame_id: int, path: pathlib.Path) -> str:
    end = time.monotonic() + PATIENCE
    value = source.evaluate(expression, frame_id, "watch").result(PATIENCE)
    if value.ref <= 0:
        raise ValueError(f"{expression} is one value: {value.value}")
    children = source.variables(value.ref, _MOST_LISTED).result(PATIENCE)
    if _is_pointed(children) and children[0].ref > 0:
        value = children[0]
        children = source.variables(value.ref, _MOST_LISTED).result(PATIENCE)
    if children and children[0].name == _LENGTH:
        table, cut = _of_map(source, children[1:], value.size, end)
        return _written(table, cut, path)
    rows = _indexed(source, children)
    cut = ""
    if not rows:
        table = [["name", "value"], *([each.name, _plain(each.value)] for each in children)]
    elif rows[0].ref > 0:
        table, cut = _with_columns(source, rows[:_MOST_ROWS], end), f"the first {_MOST_ROWS} rows of {len(rows)}" if len(rows) > _MOST_ROWS else ""
    else:
        table, cut = [["value"], *([_plain(each.value)] for each in rows)], f"the first {len(rows):,} values" if _is_cut(len(rows), value.size) else ""
    return _written(table, cut, path)


def is_part(name: str) -> bool:
    """Whether it stands for some of an array's values, not for one."""
    return _RANGE.fullmatch(name) is not None


def _is_cut(listed: int, size: int) -> bool:
    return size > listed if size else listed >= MOST_LISTED


def _is_pointed(children: list[Variable]) -> bool:
    """delve's one child of a pointer: what it leads to, without a name."""
    return len(children) == 1 and not children[0].name


def _of_map(source: VariableSource, entries: list[Variable], size: int, end: float) -> tuple[list[list[str]], str]:
    """One of Go: its values by key, with a column for each of their fields."""
    if entries and entries[0].ref > 0:
        head, *rows = _with_columns(source, entries[:_MOST_ROWS], end)
        table = [["key", *head], *([_plain(entry.name), *row] for entry, row in zip(entries, rows))]
    else:
        table = [["key", "value"], *([_plain(entry.name), _plain(entry.value)] for entry in entries)]
    shown = len(table) - 1
    return table, f"the first {shown:,} of {size:,}" if size > shown else ""


def _written(table: list[list[str]], cut: str, path: pathlib.Path) -> str:
    with path.open("w", encoding="utf-8", newline="") as file:
        csv.writer(file).writerows(table)
    return cut


def _indexed(source: VariableSource, children: list[Variable]) -> list[Variable]:
    found: list[Variable] = []
    for each in children:
        if len(found) >= _MOST_LISTED:
            break
        if is_part(each.name) and each.ref > 0:
            found += _indexed(source, source.variables(each.ref).result(PATIENCE))
        elif _INDEX.fullmatch(each.name):
            found.append(each)
    return found[:_MOST_LISTED]


def _with_columns(source: VariableSource, rows: list[Variable], end: float) -> list[list[str]]:
    read: list[dict[str, str]] = []
    for row in rows:
        if time.monotonic() > end:
            break
        parts = source.variables(row.ref).result(PATIENCE) if row.ref > 0 else []
        if _is_pointed(parts):
            parts = source.variables(parts[0].ref).result(PATIENCE) if parts[0].ref > 0 else [dataclasses.replace(parts[0], name="value")]
        named = [each for each in parts if not each.name.startswith("[[") and each.name not in ("[raw]", "length")]
        read.append({each.name: _plain(each.value) for each in named})
    head = list(dict.fromkeys(name for row in read for name in row))
    return [[f"column {name.strip('[]')}" if _INDEX.fullmatch(name) else name for name in head], *([row.get(name, "") for name in head] for row in read)]


def _plain(value: str) -> str:
    if number := _TWICE.fullmatch(value):
        return number[1]
    return value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value
