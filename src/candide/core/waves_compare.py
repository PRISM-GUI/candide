"""Two simulations side by side: which signal of one is which of the other, and where they begin to differ. Pure."""

from __future__ import annotations

import dataclasses
import heapq
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.vcd import Signal, Trace, Waves
from candide.core.waves_view import same_value, time_text

_LATEST = 2**63 - 1


@dataclass(frozen=True)
class Compared:
    """What waves shown have beside them. The times are in the unit of those shown."""

    others: dict[str, Signal]  # by the path of a signal shown, the same signal of the other waves
    starts: dict[str, array]  # by path, when it becomes other than the other one; a signal always the same is not there
    end: int  # of the other waves
    ends: dict[str, array] = dataclasses.field(default_factory=dict)  # by path, when it is the same again

    def apart(self, path: str) -> list[tuple[int, int]]:
        """From when to when it is other than the other one."""
        return list(zip(self.starts.get(path, ()), self.ends.get(path, ())))

    @property
    def differing(self) -> list[str]:
        """The first to differ first, the outermost of those that do at the same time."""
        return sorted(self.starts, key=lambda path: (self.starts[path][0], path.count("."), path))

    def starts_in(self, path: str, first: float, last: float) -> bool:
        """`last` is left out."""
        times = self.starts.get(path, ())
        return bisect_left(times, first) < bisect_left(times, last)

    def next_start(self, paths: Iterable[str], time: int, forward: bool = True) -> tuple[int, str] | None:
        """The nearest time after `time`, or before it, when one of these signals becomes other, and that signal."""
        found = [(at, path) for path in paths if (at := _beside(self.starts.get(path, ()), time, forward)) is not None]
        return (min if forward else max)(found, key=lambda each: each[0], default=None)


def compared(waves: Waves, other: Waves) -> Compared:
    """Up to the end of the shorter one."""
    by_path, by_place = _by_path(other), _by_place(other)
    power = other.exponent - waves.exponent
    others_end = _in_smaller_units(other.end, power)
    others, starts, ends, known, timed = {}, {}, {}, {}, {}
    for signal in waves.signals:
        same = by_path.get(signal.path) or by_place.get(_place(signal))
        if same is None:
            continue
        if id(same.trace) not in timed:
            timed[id(same.trace)] = _with_times(same.trace, power)
        others[signal.path] = same = dataclasses.replace(same, trace=timed[id(same.trace)])
        pair = id(signal.trace), id(same.trace)
        if pair not in known:
            known[pair] = _apart(signal, same, min(waves.end, others_end))
        if known[pair][0]:
            starts[signal.path], ends[signal.path] = known[pair]
    return Compared(others, starts, others_end, ends)


def summary(waves: Waves, beside: Compared) -> str:
    until = time_text(min(waves.end, beside.end), waves.exponent)
    if not beside.others:
        return "no signal has the same name"
    if not beside.starts:
        return f"all {len(beside.others)} signals are the same up to {until}"
    first = beside.differing[0]
    return f"{len(beside.starts)} of {len(beside.others)} signals differ, first {first} at {time_text(beside.starts[first][0], waves.exponent)}"


def differs(signal: Signal, other: Signal, time: int) -> bool:
    return not same_value(signal.trace.at(time), other.trace.at(time), _bits_of(signal, other))


def _by_path(waves: Waves) -> dict[str, Signal]:
    return {signal.path: signal for signal in waves.signals}


def _by_place(waves: Waves) -> dict[tuple[str, ...], Signal]:
    """Those that have a place of their own below the outermost module, whose name another test bench or program changes."""
    found: dict[tuple[str, ...], Signal | None] = {}
    for signal in waves.signals:
        found[_place(signal)] = None if _place(signal) in found else signal
    return {place: signal for place, signal in found.items() if signal is not None}


def _place(signal: Signal) -> tuple[str, ...]:
    return (*signal.scope[1:], signal.name)


def _with_times(trace: Trace, power: int) -> Trace:
    return trace if power == 0 else Trace(array("q", (_in_smaller_units(time, power) for time in trace.times)), trace.values)


def _in_smaller_units(time: int, power: int) -> int:
    """Those are 10**power times smaller, or larger below 0."""
    return min(time * 10**power, _LATEST) if power >= 0 else time // 10**-power


def _apart(one: Signal, two: Signal, end: int) -> tuple[array, array]:
    """When they begin to differ, and when each time they are the same again."""
    a, b, bits = one.trace, two.trace, _bits_of(one, two)
    starts, ends, apart = array("q"), array("q"), False
    if a.times == b.times and a.values == b.values:
        return starts, ends
    at_a = at_b = -1
    for time in heapq.merge(a.times, b.times):
        if time > end:
            break
        while at_a + 1 < len(a.times) and a.times[at_a + 1] <= time:
            at_a += 1
        while at_b + 1 < len(b.times) and b.times[at_b + 1] <= time:
            at_b += 1
        was, apart = apart, not same_value(_value(a, at_a), _value(b, at_b), bits)
        if apart != was:
            (starts if apart else ends).append(time)
    if apart:
        ends.append(end)
    return starts, ends


def _bits_of(one: Signal, two: Signal) -> int:
    return max(one.width, two.width) if one.kind == two.kind == "bits" else 0


def _value(trace: Trace, index: int) -> str | None:
    return trace.values[index] if index >= 0 else None


def _beside(times: array, time: int, forward: bool) -> int | None:
    at = bisect_right(times, time) if forward else bisect_right(times, time - 1) - 1
    return times[at] if 0 <= at < len(times) else None
