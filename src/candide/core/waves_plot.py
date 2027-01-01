"""The waves as the rows of PRISM's plot: a module's name above its signals, the other waves' values below those that differ. Pure."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from typing import NamedTuple

from candide.core.vcd import Signal
from candide.core.waves_compare import Compared
from candide.core.waves_view import Row, shared_scope

WAVE_HEIGHT = 18  # pixels, without the gap
GAPS = (2, 6, 12, 20, 30, 40)
Changes = Callable[[Row, Signal], object]
_RADICES = {"names": "hex", "hex": "hex", "dec": "decimal", "signed": "signed", "bin": "binary", "oct": "octal", "ascii": "ascii"}  # PRISM's names
_OTHERS = "#8a8f98"  # the colour of the waves beside


class Line(NamedTuple):
    row: int | None  # which of the rows chosen; None: a module's name
    said: dict  # what set_waves() takes


def next_gap(now: int, wider: bool) -> int | None:
    """None: there is none wider, or smaller."""
    return next((gap for gap in GAPS if gap > now), None) if wider else next((gap for gap in reversed(GAPS) if gap < now), None)


def spaced(said: dict, gap: int) -> dict:
    """What set_waves() takes, a curve as high as without the gap: its rows, each with its gap, are fewer."""
    return said | {"rows": max(1, round(said["rows"] * (WAVE_HEIGHT + GAPS[0]) / (WAVE_HEIGHT + gap)))} if "rows" in said else said


def lines_of(rows: Sequence[Row], beside: Compared | None, beside_title: str, changes: Changes) -> list[Line]:
    """`changes`: a signal's in the way of its row, as set_waves() takes them."""
    scopes = [row.signal.scope for row in rows]
    shared = shared_scope(rows)
    lines: list[Line] = []
    for scope, group in itertools.groupby(enumerate(rows), key=lambda each: each[1].signal.scope):
        if len(set(scopes)) > 1:
            lines.append(Line(None, {"name": ".".join(scope[max(shared - 1, 0):]), "heading": True}))
        for number, row in group:
            lines += _signal_lines(number, row, beside, beside_title, changes)
    return lines


def rows_moved(lines: Sequence[Line], line: int, to: int) -> list[int]:
    """The rows in their order once the line is dragged to `to`; under a module's name, all of its rows go with it."""
    carried = _carried(lines, line)
    order = list(dict.fromkeys(each.row for each in lines if each.row is not None))
    rest = [each for number, each in enumerate(lines) if number != line]
    before = next((each.row for each in rest[to:] if each.row is not None), None)
    if before in carried:
        return order
    left = [row for row in order if row not in carried]
    at = len(left) if before is None else left.index(before)
    return left[:at] + carried + left[at:]


def _carried(lines: Sequence[Line], line: int) -> list[int]:
    if lines[line].row is not None:
        return [lines[line].row]
    below = itertools.takewhile(lambda each: each.row is not None, lines[line + 1:])
    return list(dict.fromkeys(each.row for each in below))


def _signal_lines(number: int, row: Row, beside: Compared | None, title: str, changes: Changes) -> list[Line]:
    path = row.signal.path
    if beside is None or path not in beside.starts:
        return [Line(number, _said(row, row.signal, changes))]
    own = _said(row, row.signal, changes) | {"marks": beside.apart(path)}
    other = _said(row, beside.others[path], changes) | {"name": f"  in {title}", "color": _OTHERS}
    return [Line(number, own), Line(number, other)]


def _said(row: Row, signal: Signal, changes: Changes) -> dict:
    said = {"name": signal.name, "changes": changes(row, signal)}
    if signal.kind == "bits" and signal.width > 1 and (row.written != "names" or row.curve):
        said |= {"radix": _RADICES[row.written], "width": signal.width}
    if row.color:
        said["color"] = row.color
    if row.curve and signal.kind != "text":
        said |= {"curve": True, "rows": row.tall}
    return said
