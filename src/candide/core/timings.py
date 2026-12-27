"""The times of a program's runs, and how they changed: parsed from what benchmark tools print, kept in a small file,
compared with a rank test."""

from __future__ import annotations

import functools
import json
import logging
import math
import pathlib
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass

import pydantic

from candide.core.ansi import strip_ansi
from candide.core.files import read_json, write_atomic

_LOGGER = logging.getLogger(__name__)
_MAX_BYTES = 20 * 1024 * 1024
_MOST_PER_PROGRAM = 50
_MOST_ALL = 500
_LONGEST_NAME = 200
_MOST_NAMES = 500
_LONGEST_LINE = 2000
_MIN_SAMPLES = 5
_COUNTED = 12  # values of a side, up to which every order is counted
_SURE_P = 0.01
_SURE_DIFFER = 0.05  # a computer is a few percent faster or slower from one minute to the next

_UNIT_SCALE = {"ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}
_CRITERION_UNITS = {"ps": 1e-12, "ns": 1e-9, "us": 1e-6, "µs": 1e-6, "μs": 1e-6, "ms": 1e-3, "s": 1.0}
_GOOGLE_SKIP = ("_mean", "_median", "_stddev", "_cv")


@dataclass(frozen=True)
class Timed:
    name: str  # "" for the whole program
    seconds: tuple[float, ...]  # one for each run


@dataclass(frozen=True)
class Measure:
    program: str
    when: str  # ISO, local time, to the second
    commit: str  # its short name, "" without git
    is_changed: bool  # files differed from that commit
    parts: tuple[Timed, ...]  # the whole program first


@dataclass(frozen=True)
class Change:
    name: str
    seconds: float  # the median now
    spread: float  # half of the distance between the first and the third quartile
    before: float | None  # the median then
    factor: float | None  # before / seconds: 2.0 is twice as fast
    is_sure: bool  # the difference is no chance


_MEASURES = pydantic.TypeAdapter(list[Measure])


def benchmarks_of(lines: Iterable[str]) -> dict[str, float]:
    """Seconds of one iteration, by name, in the order printed, from what a benchmark library prints."""
    results: dict[str, float] = {}
    gb_active = False
    nb_unit: str | None = None
    prev_line: str | None = None
    for raw in lines:
        if len(raw) > _LONGEST_LINE:
            prev_line = None
            continue
        line = strip_ansi(raw)
        stripped = line.strip()
        if not stripped:
            prev_line = None
            continue
        matched = True
        if stripped.startswith("Benchmark") and "Time" in stripped and "CPU" in stripped and "Iterations" in stripped:
            gb_active = True
        elif nb_unit is None and (unit := _nanobench_header_unit(stripped)) is not None:
            nb_unit = unit
        elif nb_unit is not None and (found := _nanobench_row(stripped, nb_unit)) is not None:
            _add(results, *found)
        elif gb_active and (found := _google_line(stripped)) is not None:
            _add(results, *found)
        elif (found := _go_line(stripped)) is not None:
            _add(results, *found)
        elif (found := _rust_line(stripped)) is not None:
            _add(results, *found)
        elif "time:" in stripped and (found := _criterion_line(line, stripped, prev_line)) is not None:
            _add(results, *found)
        else:
            matched = False
        prev_line = None if matched or stripped.startswith("|") else stripped
    return results


def gathered(walls: Sequence[float], printed: Sequence[dict[str, float]]) -> tuple[Timed, ...]:
    """The whole program first, then each benchmark that every run printed, in the order of the first run."""
    parts = [Timed("", tuple(walls))]
    if not printed:
        return tuple(parts)
    common = set(printed[0])
    for run in printed[1:]:
        common &= set(run)
    for name in printed[0]:
        if name in common:
            parts.append(Timed(name, tuple(run[name] for run in printed)))
    return tuple(parts)


def compared(now: Measure, before: Measure | None) -> list[Change]:
    """One change for each part of `now`; `before` is found by name."""
    old_parts = {part.name: part for part in before.parts} if before is not None else {}
    changes = []
    for part in now.parts:
        seconds = statistics.median(part.seconds) if part.seconds else 0.0
        spread = _spread(part.seconds)
        old = old_parts.get(part.name)
        if old is None or not old.seconds:
            changes.append(Change(part.name, seconds, spread, None, None, False))
            continue
        before_median = statistics.median(old.seconds)
        factor = before_median / seconds if seconds and before_median else None
        sure = factor is not None and _medians_differ(part.seconds, old.seconds) and _mann_whitney_sure(part.seconds, old.seconds)
        changes.append(Change(part.name, seconds, spread, before_median, factor, sure))
    return changes


def said_time(seconds: float) -> str:
    """Three significant figures, in ns, µs, ms, s, or minutes and seconds from 120 s."""
    if seconds <= 0:
        return "0 s"
    if seconds >= 120:
        minutes = int(seconds // 60)
        rest = _round_3_sig(seconds - minutes * 60)
        if rest >= 60:
            minutes, rest = minutes + 1, 0.0
        return f"{minutes} min {_format_number(rest)} s"
    units = [("ns", 1e-9), ("µs", 1e-6), ("ms", 1e-3), ("s", 1.0)]
    index = 0
    for i, (_unit, scale) in enumerate(units):
        if seconds >= scale:
            index = i
    value = _round_3_sig(seconds / units[index][1])
    while value >= 1000 and index < len(units) - 1:
        index += 1
        value = _round_3_sig(seconds / units[index][1])
    return f"{_format_number(value)} {units[index][0]}"


def said_change(change: Change) -> str:
    if change.before is None:
        return ""
    if not change.is_sure or change.factor is None:
        return "about the same"
    factor = change.factor
    if factor >= 1.1:
        return f"{factor:.1f}× faster"
    if factor <= 1 / 1.1:
        return f"{1 / factor:.1f}× slower"
    if factor > 1:
        return f"{round((1 - 1 / factor) * 100)}% faster"
    return f"{round((1 / factor - 1) * 100)}% slower"


def read(file: pathlib.Path) -> list[Measure]:
    """All the measures kept in `file`, the oldest first; [] when there is none or it is damaged."""
    data = read_json(file, _MAX_BYTES, allow_symlink=False)
    if data is None:
        return []
    try:
        return _MEASURES.validate_python(data)
    except ValueError:
        return []


def keep(file: pathlib.Path, measure: Measure) -> list[Measure]:
    """Adds `measure` at the end and gives all, the oldest first; at most 50 for each program and 500 in all."""
    measures = read(file)
    measures.append(measure)
    count: dict[str, int] = {}
    kept_indices: set[int] = set()
    for i in range(len(measures) - 1, -1, -1):
        program = measures[i].program
        count[program] = count.get(program, 0) + 1
        if count[program] <= _MOST_PER_PROGRAM:
            kept_indices.add(i)
    kept = [m for i, m in enumerate(measures) if i in kept_indices]
    if len(kept) > _MOST_ALL:
        kept = kept[-_MOST_ALL:]
    try:
        write_atomic(file, json.dumps([asdict(m) for m in kept]))
    except OSError as error:
        _LOGGER.warning("the measures are not kept: %s", error)
    return kept


# The five formats, one line each


def _google_line(line: str) -> tuple[str, float] | None:
    """`BM_Sort/1024  5123 ns  5120 ns  136000`: name, wall time and unit, CPU time and unit, iterations."""
    parts = line.split()
    if len(parts) < 6:
        return None
    name = parts[0]
    if name.endswith(_GOOGLE_SKIP):
        return None
    try:
        wall = float(parts[1])
        float(parts[3])
        int(parts[5])
    except ValueError:
        return None
    scale = _UNIT_SCALE.get(parts[2])
    if scale is None or parts[4] not in _UNIT_SCALE:
        return None
    return name, wall * scale


def _go_line(line: str) -> tuple[str, float] | None:
    """`BenchmarkSort-8  10000  123456 ns/op  ...`: the name without the last `-8`, the first `ns/op` field."""
    if not line.startswith("Benchmark"):
        return None
    parts = line.split()
    if len(parts) < 3:
        return None
    name = parts[0]
    base, _, suffix = name.rpartition("-")
    if suffix.isdigit():
        name = base
    for i in range(1, len(parts) - 1):
        unit = parts[i + 1]
        if not unit.endswith("/op"):
            continue
        scale = _UNIT_SCALE.get(unit[:-3])
        if scale is None:
            continue
        try:
            value = float(parts[i])
        except ValueError:
            continue
        return name, value * scale
    return None


def _rust_line(line: str) -> tuple[str, float] | None:
    """`test sort_all ... bench:  12,345 ns/iter (+/- 678)`: thousands with commas, decimals allowed."""
    if not line.startswith("test "):
        return None
    name, separator, after = line[5:].partition(" ... bench:")
    if not separator:
        return None
    parts = after.split()
    if len(parts) < 2 or not parts[1].endswith("/iter"):
        return None
    scale = _UNIT_SCALE.get(parts[1][:-5])
    if scale is None:
        return None
    try:
        value = float(parts[0].replace(",", ""))
    except ValueError:
        return None
    return name.strip(), value * scale


def _criterion_line(line: str, stripped: str, prev_line: str | None) -> tuple[str, float] | None:
    """`sort 1024  time:  [1.2345 ms 1.2456 ms 1.2567 ms]`, the middle one; a long name is alone on the line before."""
    before, _, after = stripped.partition("time:")
    name = before.strip()
    if not name and line[0] in " \t" and prev_line is not None:
        name = prev_line
    if not name:
        return None
    after = after.strip()
    if not after.startswith("["):
        return None
    end = after.find("]")
    if end == -1:
        return None
    values = after[1:end].split()
    if len(values) < 6:
        return None
    try:
        middle = float(values[2].replace(",", ""))
    except ValueError:
        return None
    scale = _CRITERION_UNITS.get(values[3])
    if scale is None:
        return None
    return name, middle * scale


def _nanobench_header_unit(line: str) -> str | None:
    """The unit of the first cell of `|  ns/op | op/s | err% | total | benchmark`."""
    if not line.startswith("|"):
        return None
    cells = [cell.strip() for cell in line.split("|")]
    if len(cells) < 3:
        return None
    first = cells[1]
    for unit in ("ns/op", "us/op", "ms/op", "s/op"):
        if first == unit:
            return unit[:-3]
    return None


def _nanobench_row(line: str, unit: str) -> tuple[str, float] | None:
    """A row of the Markdown table: the first cell is the time, the last the name, often in backquotes."""
    if not line.startswith("|"):
        return None
    cells = [cell.strip() for cell in line.split("|")]
    if len(cells) < 4:
        return None
    try:
        value = float(cells[1].replace(",", ""))
    except ValueError:
        return None
    name = next((cell for cell in reversed(cells) if cell), "").strip("`")
    if not name:
        return None
    scale = _UNIT_SCALE.get(unit)
    if scale is None:
        return None
    return name, value * scale


def _add(results: dict[str, float], name: str, seconds: float) -> None:
    if len(name) > _LONGEST_NAME:
        name = name[:_LONGEST_NAME]
    if name not in results and len(results) >= _MOST_NAMES:
        return
    results[name] = seconds


# The comparison


def _spread(values: tuple[float, ...]) -> float:
    """Half of the distance between the first and the third quartile; the median is left out of both halves."""
    if len(values) < 2:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    lower = ordered[:mid]
    upper = ordered[mid:] if len(ordered) % 2 == 0 else ordered[mid + 1 :]
    return (statistics.median(upper) - statistics.median(lower)) / 2


def _medians_differ(now: tuple[float, ...], before: tuple[float, ...]) -> bool:
    a, b = statistics.median(now), statistics.median(before)
    largest = max(a, b)
    return largest > 0 and abs(a - b) / largest >= _SURE_DIFFER


def _mann_whitney_sure(now: tuple[float, ...], before: tuple[float, ...]) -> bool:
    """A two-sided Mann-Whitney U test: exact for a few values, else its normal approximation, corrected for ties and for continuity."""
    n1, n2 = len(now), len(before)
    if n1 < _MIN_SAMPLES or n2 < _MIN_SAMPLES:
        return False
    combined = sorted([(value, 0) for value in now] + [(value, 1) for value in before])
    ranks = [0.0] * len(combined)
    tie_sum = 0
    i = 0
    while i < len(combined):
        j = i
        while j < len(combined) and combined[j][0] == combined[i][0]:
            j += 1
        rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            ranks[k] = rank
        if j - i > 1:
            tie_sum += (j - i) ** 3 - (j - i)
        i = j
    r1 = sum(rank for rank, (_, side) in zip(ranks, combined) if side == 0)
    u1 = r1 - n1 * (n1 + 1) / 2
    u = min(u1, n1 * n2 - u1)
    n = n1 + n2
    if not tie_sum and max(n1, n2) <= _COUNTED:
        return 2 * sum(_orders(each, n1, n2) for each in range(int(u) + 1)) / math.comb(n, n1) < _SURE_P
    mu = n1 * n2 / 2
    sigma = math.sqrt(n1 * n2 / 12 * ((n + 1) - tie_sum / (n * (n - 1))))
    if sigma == 0:
        return False
    z = (u - mu + 0.5) / sigma if u < mu else (u - mu - 0.5) / sigma if u > mu else 0.0
    p = 2 * (1 - _normal_cdf(abs(z)))
    return p < _SURE_P


@functools.cache
def _orders(u: int, n1: int, n2: int) -> int:
    """In how many orders of so many values of each side U is `u`."""
    if u < 0 or n1 < 0 or n2 < 0:
        return 0
    if n1 == 0 or n2 == 0:
        return int(u == 0)
    return _orders(u - n2, n1 - 1, n2) + _orders(u, n1, n2 - 1)


def _normal_cdf(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


# What is said


def _round_3_sig(value: float) -> float:
    if value == 0:
        return 0.0
    factor = 10.0 ** (math.floor(math.log10(abs(value))) - 2)
    return round(value / factor) * factor


def _format_number(value: float) -> str:
    return f"{value:g}"
