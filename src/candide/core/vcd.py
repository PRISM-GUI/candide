"""Waves: the changes of a simulation's signals, read from a VCD file (IEEE 1364, chapter 18). GHDL, Icarus,
Verilator, Amaranth and Migen all write it. Pure: no window. The file may be a stranger's."""

from __future__ import annotations

import functools
import pathlib
import re
from array import array
from bisect import bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import BinaryIO

MOST_CHANGES = 3_000_000
MOST_BYTES = 200_000_000
MADE_UP = "made_by_GHDL"  # the outermost scope of the wires that are in no file of the project
_MOST_SIGNALS = 100_000
_WIDEST = 65_536  # bits
_DEEPEST = 100  # modules in modules
_LONGEST_WORD = 1_000_000
_LONGEST_NAME = 200
_BLOCK = 1 << 20
_UNITS = {"s": 0, "ms": -3, "us": -6, "ns": -9, "ps": -12, "fs": -15}
_TIMESCALE = re.compile(r"(10{0,2})([munpf]?s)")
_BITS = b"01xXzZuUwWlLhH-"
_ONE_BIT = {bit: chr(bit).lower() for bit in _BITS}
_CONSTANTS = (b"parameter", b"localparam")
_TEXT_KINDS = {"string": "text", "real": "real", "realtime": "real"}


class WavesError(ValueError):
    """A file that has no waves to show; the message says why."""


@dataclass
class Trace:
    """One wire's changes: at `times[i]` it became `values[i]`. Bits are lower case, those on the left left out as
    the file does: a short word for a wide wire must not cost its width."""

    times: array = field(default_factory=lambda: array("q"))
    values: list[str] = field(default_factory=list)

    def index_at(self, time: int) -> int:
        """-1 before the first change."""
        return bisect_right(self.times, time) - 1

    def at(self, time: int) -> str | None:
        index = self.index_at(time)
        return self.values[index] if index >= 0 else None

    def next_change(self, time: int) -> int | None:
        index = self.index_at(time) + 1
        return self.times[index] if index < len(self.times) else None

    def previous_change(self, time: int) -> int | None:
        index = bisect_right(self.times, time - 1) - 1
        return self.times[index] if index >= 0 else None


@dataclass(frozen=True)
class Signal:
    scope: tuple[str, ...]  # the modules it is in, the outermost first
    name: str
    width: int
    kind: str  # "bits", "real" or "text" (a state's name)
    trace: Trace
    constant: bool = False  # a parameter

    @property
    def path(self) -> str:
        return ".".join((*self.scope, self.name))


@dataclass(frozen=True)
class Waves:
    signals: tuple[Signal, ...]
    exponent: int  # a time is so many 10**exponent seconds
    end: int
    note: str = ""  # what was left out


def read_vcd(path: pathlib.Path, most_changes: int = MOST_CHANGES, most_bytes: int = MOST_BYTES) -> Waves:
    try:
        with path.open("rb") as file:
            return waves_in(file, most_changes, most_bytes)
    except OSError as error:
        raise WavesError(f"cannot read the waves: {error.strerror or error}") from error


def waves_in(file: BinaryIO, most_changes: int = MOST_CHANGES, most_bytes: int = MOST_BYTES) -> Waves:
    words = _Words(file, most_bytes)
    exponent, signals, traces = _header(iter(words))
    end, note = _changes(iter(words), traces, most_changes)
    return Waves(tuple(signals), exponent, end, note or words.note)


class _Words:
    """The file's words, read a block at a time."""

    def __init__(self, file, most_bytes: int):
        self._file = file
        self._left = most_bytes
        self.note = ""
        self._iterator = self._read(most_bytes)

    def __iter__(self) -> Iterator[bytes]:
        return self._iterator

    def _read(self, most_bytes: int) -> Iterator[bytes]:
        rest = b""
        while block := self._file.read(min(_BLOCK, self._left)):
            self._left -= len(block)
            words = (rest + block).split()
            rest = words.pop() if words and not block[-1:].isspace() else b""
            if len(rest) > _LONGEST_WORD:
                raise WavesError("this is no VCD file: it has a word without an end")
            yield from words
        if self._left <= 0 and self._file.read(1):
            self.note = f"Only the first {most_bytes // 1_000_000} MB of the waves are shown."
        elif rest:
            yield rest


def _header(words: Iterator[bytes]) -> tuple[int, list[Signal], dict[bytes, Trace]]:
    exponent, scope, signals, traces = -12, [], [], {}
    for word in words:
        if word[:1] != b"$":
            break
        said = _section(words)
        if word == b"$enddefinitions":
            if not signals:
                raise WavesError("the simulation wrote no signal")
            return exponent, signals, traces
        if word == b"$timescale":
            exponent = _exponent(b"".join(said).decode("ascii", "replace"))
        elif word == b"$scope":
            scope.append(_name(said[1:]))
        elif word == b"$upscope" and scope:
            scope.pop()
        elif word == b"$var" and len(said) >= 4:
            signals.append(_signal(said, tuple(scope), traces))
        if len(signals) > _MOST_SIGNALS or len(scope) > _DEEPEST:
            raise WavesError("too many signals to show: have the test bench write fewer")
    raise WavesError("this is no VCD file, or its beginning only")


def _section(words: Iterator[bytes]) -> list[bytes]:
    """The words up to its $end; the first ones of a long one."""
    said = []
    for word in words:
        if word == b"$end":
            break
        if len(said) < 20:
            said.append(word)
    return said


def _exponent(text: str) -> int:
    if (scale := _TIMESCALE.fullmatch(text)) is None:
        raise WavesError(f"unknown time unit {text[:20]!r}")
    return _UNITS[scale[2]] + len(scale[1]) - 1


def _signal(said: list[bytes], scope: tuple[str, ...], traces: dict[bytes, Trace]) -> Signal:
    kind, width, key, *name = said
    bits = int(width) if width.isdigit() and len(width) < 10 else 0
    if not 0 < bits <= _WIDEST:
        raise WavesError(f"a signal of {width[:20].decode('ascii', 'replace')} bits")
    shown = _TEXT_KINDS.get(kind.decode("ascii", "replace"), "bits")
    return Signal(scope, _name(name).split("[")[0] or "?", bits, shown, traces.setdefault(key, Trace()), kind in _CONSTANTS)


def _name(words: list[bytes]) -> str:
    """Printable: an escape code in it would reach the terminal that shows it."""
    text = b"".join(words)[:_LONGEST_NAME].decode("utf-8", "replace")
    return "".join(letter if letter.isprintable() else "?" for letter in text)


def _changes(words: Iterator[bytes], traces: dict[bytes, Trace], most: int) -> tuple[int, str]:
    """One loop without calls for a bit: a simulation has millions of them."""
    lists = {key: (trace.times, trace.values) for key, trace in traces.items()}
    time, left, one_bit = 0, most, _ONE_BIT
    value_of = functools.lru_cache(10_000)(_value)
    for word in words:
        first = word[0]
        if first == 35:  # "#": a time
            time = now if (now := _time(word)) > time else time
            continue
        if first in one_bit:
            key, value = word[1:], one_bit[first]
        elif first in b"bBrRsS":
            key, value = next(words, b""), value_of(word)
        else:
            if word == b"$comment":
                _section(words)
            continue
        if key not in lists:
            continue
        times, values = lists[key]
        if times and times[-1] == time:  # it settled: what it was before at this time is not seen
            times.pop()
            values.pop()
        if not values or values[-1] != value:
            times.append(time)
            values.append(value)
        left -= 1
        if left == 0:
            return time, f"Only the first {most:,} changes are shown."
    return time, ""


def _time(word: bytes) -> int:
    return int(word[1:]) if word[1:].isdigit() and len(word) < 20 else 0


def _value(word: bytes) -> str:
    if word[:1] in b"bB":
        return word[1:].decode("ascii").lower() if not word[1:].translate(None, _BITS) else "x"
    return _name([word[1:]])

