"""A profile: which functions called which, and the time of each. Read from folded text, a line a stack from the outside in
(`main;load;read 12`): what candide/sampler.py writes, `py-spy record --format raw`, and the stackcollapse scripts."""

from __future__ import annotations

import math
import pathlib
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import groupby
from typing import NamedTuple

from candide.core import hot_lines
from candide.core.hot_lines import Line
from candide.core.thread_times import Thread

SUFFIXES = (".folded", ".collapsed")
MOST_BYTES = 32 * 1024 * 1024
MOST_STACKS = 100_000
_DEEPEST = 1000
_LONGEST_NAME = 160
_MANY_BYTES = 10 * 1024  # from there on, as KB
_SAME = 0.02  # a time that changes by less says nothing
_MOST_THREADS = 8  # told to an agent, the longest first
_CELL = re.compile(r"In\[(\d{1,9})\]")
_COMPILERS_OWN = re.compile(r" ?\[clone |\.(?:isra|part|constprop|cold|lto_priv|llvm)\b")


@dataclass(frozen=True)
class Function:
    name: str
    path: str = ""  # "" when it is not known, as for C++
    line: int = 0  # the first one, from 1; 0 when it is not known
    is_thread: bool = False  # what a stack starts from, and no function


@dataclass(frozen=True)
class Row:
    label: str
    function: Function
    own: float
    total: float  # with what it called; a function that calls itself counts once
    share: float  # of the whole, from 0 to 1
    is_least: bool = False  # `total` may be more: not all that it calls is known


class Step(NamedTuple):
    """One time something ran, for a profile that knows when."""

    thread: str
    start: float  # seconds from the first one
    end: float
    frame: str


@dataclass(frozen=True)
class Profile:
    title: str
    unit: str  # "s", "bytes", or "samples" when what one stands for is not known
    stacks: tuple[tuple[tuple[str, ...], float], ...]  # labels, for PRISM's set_flame_graph
    functions: dict[str, Function]  # by label
    rows: tuple[Row, ...]  # the most own time first
    total: float
    note: str = ""  # what the times are, and what is missing
    timeline: tuple[tuple[str, list[tuple[float, float, str]]], ...] = ()  # for set_timeline; empty when only sums are known
    notebook: str = ""  # whose cells the functions of `In[3]` are in
    lines: tuple[Line, ...] = ()  # of the project, the most time first: with what each called elsewhere
    counts: str = ""  # what the processor counted, in words
    before: float = 0.0  # the total of the profile of the same thing before this one
    outside: bool = False  # of a program that was not started from here: not for an agent to read
    threads: tuple[Thread, ...] = ()  # of a compiled program, the longest first; empty when they were not watched


def with_steps(profile: Profile, steps: Iterable[Step]) -> Profile:
    """`steps` by thread; each is named as in the rest of the profile."""
    labels = {(function.name, function.path): label for label, function in profile.functions.items()}
    known: dict[str, Function] = {}

    def label(frame: str) -> str:
        function = _function(frame, known)
        return labels.get((function.name, function.path)) or _short(function)

    tracks = groupby(steps, key=lambda step: step.thread)
    return replace(profile, timeline=tuple((thread, [(step.start, step.end, label(step.frame)) for step in some]) for thread, some in tracks))


def read(
    text: str, title: str, *, unit: str = "samples", per_unit: float = 1.0, threads: bool = False, note: str = ""
) -> Profile:
    """`threads`: each stack starts with the name of its thread. Lines that say nothing are passed over."""
    weights: dict[tuple[Function, ...], float] = defaultdict(float)
    known: dict[str, Function] = {}
    left_out = 0
    text, lines = hot_lines.split(text)
    for line in text.splitlines():
        found = _stack(line, threads, known)
        if found is None:
            continue
        stack, weight = found
        if stack in weights or len(weights) < MOST_STACKS:
            weights[stack] += weight / per_unit
        else:
            left_out += 1
    profile = of_weights(weights, title, unit, "; ".join(filter(None, [note, f"{left_out} stacks more are not counted" if left_out else ""])))
    return replace(profile, lines=hot_lines.read(lines, per_unit))


def of_weights(weights: dict[tuple[Function, ...], float], title: str, unit: str, note: str = "") -> Profile:
    stacks = _with_first_lines(weights)
    labels = labels_of(dict.fromkeys(function for stack in stacks for function in stack))
    return Profile(
        title,
        unit,
        tuple((tuple(labels[each] for each in stack), weight) for stack, weight in stacks.items()),
        {label: function for function, label in labels.items()},
        _rows(stacks, labels),
        sum(stacks.values()),
        note,
    )


def _stack(line: str, threads: bool, known: dict[str, Function]) -> tuple[tuple[Function, ...], float] | None:
    names, _, weight = line.strip().rpartition(" ")
    try:
        amount = float(weight)
    except ValueError:
        return None
    frames = [name.strip() for name in names.split(";") if name.strip()]
    if not frames or not math.isfinite(amount) or amount <= 0:
        return None
    first = [Function(frames[0], is_thread=True)] if threads else []
    return (*first, *(_function(frame, known) for frame in frames[len(first) : _DEEPEST])), amount


def _function(frame: str, known: dict[str, Function]) -> Function:
    """One object for all the times it is met: a large file names few functions, many times."""
    if frame not in known:
        known[frame] = _placed(frame)
    return known[frame]


def _placed(frame: str) -> Function:
    """`name (path:line)`, or a name alone."""
    name, _, place = frame.partition(" (")
    path, _, line = place.removesuffix(")").rpartition(":")
    known = frame.endswith(")") and path and line.isdecimal() and len(line) < 10
    return Function(name, path, int(line)) if known else Function(frame)


def _with_first_lines(weights: dict[tuple[Function, ...], float]) -> dict[tuple[Function, ...], float]:
    """py-spy names the line that ran, so a function has several: one function, at the first of them. Lambdas have one
    name for all those of a function, and stay apart."""
    functions = {each for stack in weights for each in stack}
    lines: dict[tuple[str, str], int] = {}
    for each in functions:
        lines[each.name, each.path] = min(each.line, lines.get((each.name, each.path), each.line))
    moved = {each: _moved_to(each, lines[each.name, each.path]) for each in functions}
    merged: dict[tuple[Function, ...], float] = defaultdict(float)
    for stack, weight in weights.items():
        merged[tuple(moved[each] for each in stack)] += weight
    return merged


def _moved_to(function: Function, line: int) -> Function:
    stays = function.line == line or function.name.endswith("<lambda>")
    return function if stays else replace(function, line=line)


def _rows(stacks: dict[tuple[Function, ...], float], labels: dict[Function, str]) -> tuple[Row, ...]:
    own: dict[Function, float] = defaultdict(float)
    total: dict[Function, float] = defaultdict(float)
    for stack, weight in stacks.items():
        own[stack[-1]] += weight
        for function in set(stack):
            total[function] += weight
    whole = sum(stacks.values())
    rows = [Row(labels[each], each, own[each], total[each], total[each] / whole) for each in total if not each.is_thread]
    return tuple(sorted(rows, key=lambda row: (-row.own, -row.total, row.label)))


# Short names


def labels_of(functions: Iterable[Function]) -> dict[Function, str]:
    """The short name of each, with its file, then its line, where two would have the same."""
    labels: dict[Function, str] = {}
    taken: set[str] = set()
    left = list(functions)
    for naming in (_short, _with_file, _with_line, _whole):
        named = defaultdict(list)
        for function in left:
            named[naming(function)].append(function)
        left = [each for name, same in named.items() for each in same if len(same) > 1 or name in taken]
        alone = {same[0]: name for name, same in named.items() if len(same) == 1 and name not in taken}
        labels |= alone
        taken |= set(alone.values())
    return labels | {function: f"{_whole(function)} #{number}" for number, function in enumerate(left, 2)}


def _short(function: Function) -> str:
    if function.name == "<module>" and function.path:
        name = _file_name(function)
    elif function.path and "(" not in function.name:
        name = function.name.replace(".<locals>", "")
    else:
        name = short_cpp(function.name)
    return name if len(name) <= _LONGEST_NAME else f"{name[:_LONGEST_NAME]}\u2026"


def _file_name(function: Function) -> str:
    return re.split(r"[\\/]", function.path)[-1]


def _with_file(function: Function) -> str:
    return f"{_short(function)} ({_file_name(function)})" if function.path else _whole(function)


def _with_line(function: Function) -> str:
    return f"{_short(function)} ({_file_name(function)}:{function.line})" if function.path else _whole(function)


def _whole(function: Function) -> str:
    return f"{function.name} ({function.path}:{function.line})" if function.path else function.name


def short_cpp(name: str) -> str:
    """Without what it takes, nor what its templates are given."""
    name = _COMPILERS_OWN.split(name, maxsplit=1)[0].replace("(anonymous namespace)", "{anonymous}")
    if "operator" in name or name.startswith(("<", "[", "(")):
        return name
    kept, depth = [], 0
    for letter in name.replace("->", "\u2192"):
        if letter in "<(":
            kept.append("<\u2026>" if letter == "<" and depth == 0 else "")
            depth += 1
        elif letter in ">)":
            depth = max(depth - 1, 0)
        elif depth == 0:
            kept.append(letter)
    return "".join(kept).removesuffix(" const").strip() or name


# What is said of one


def drawn(profile: Profile) -> tuple[list[tuple[tuple[str, ...], float]], str]:
    """The stacks and their unit, for an axis one can read."""
    if profile.unit != "bytes" or profile.total < _MANY_BYTES:
        return list(profile.stacks), profile.unit
    return [(stack, weight / 1024) for stack, weight in profile.stacks], "KB"


def amount(value: float, unit: str) -> str:
    if unit == "bytes" and value >= _MANY_BYTES:
        return f"{value / 1024:.1f} KB"
    if unit != "s":
        return f"{value:.0f} {unit}"
    return f"{value:.2f} s" if value >= 1 else f"{value * 1000:.1f} ms"


def change(profile: Profile) -> str:
    """Since the profile of the same thing before this one."""
    if profile.before <= 0:
        return ""
    if profile.unit == "bytes":
        more = round(profile.total - profile.before)
        return f"{amount(abs(more), 'bytes')} {'more' if more > 0 else 'less'} than before" if more else "as before"
    ratio = profile.total / profile.before
    if abs(ratio - 1) < _SAME:
        return "as before"
    return f"{abs(ratio - 1):.0%} {'more' if ratio > 1 else 'less'} than before ({amount(profile.before, profile.unit)})"


def cell_number(function: Function) -> int | None:
    """Of a function written in a notebook's cell: the number the cell had when it ran."""
    found = _CELL.fullmatch(function.path)
    return int(found[1]) if found else None


def is_cell(path: str) -> bool:
    return _CELL.fullmatch(path) is not None


def place(function: Function, root: pathlib.Path) -> str:
    """`path:line`, from the project's folder when it is in it; "" when it is not known."""
    if not function.path:
        return ""
    path = pathlib.Path(function.path)
    inside = path.relative_to(root).as_posix() if path.is_relative_to(root) else function.path
    return f"{inside}:{function.line}"


def elsewhere(function: Function, root: pathlib.Path) -> bool:
    """On another computer, by its name alone: on Windows, only to ask whether such a file is there gives that computer
    the user's name and a proof of the password; a profile may come from anyone."""
    path = pathlib.PureWindowsPath(function.path)
    return path.drive.startswith("\\\\") and not path.is_relative_to(pathlib.PureWindowsPath(root))


def hottest(profile: Profile, root: pathlib.Path, limit: int) -> str:
    """The functions with the most time of their own, a line each, then the threads of a compiled program."""
    said = ", ".join(filter(None, [f"{profile.title}: {amount(profile.total, profile.unit)} in all", change(profile)])) + (f" ({profile.note})" if profile.note else "")
    lines = [
        f"{amount(row.own, profile.unit)} own ({row.own / profile.total:.0%}), {'at least ' if row.is_least else ''}{amount(row.total, profile.unit)} "
        f"with what {'is under it' if profile.unit == 'bytes' else 'it calls'} ({row.share:.0%}): {row.label}{_at(place(row.function, root))}"
        for row in profile.rows[: max(limit, 1)]
    ]
    by_line = [f"{amount(each.own, profile.unit)} ({each.own / profile.total:.0%}): {place(Function('', each.path, each.line), root)}  {each.text}".rstrip() for each in profile.lines[: max(limit, 1)]]
    if by_line:
        by_line.insert(0, "By line of the project, with what each calls elsewhere:")
    threads = [_one_thread(each) for each in profile.threads[:_MOST_THREADS]]
    return "\n".join(filter(None, [said, profile.counts, *lines, *by_line, *threads]))


def _one_thread(thread: Thread) -> str:
    """What it did while the program ran: how long it ran, was ready to run, and waited, and for what."""
    name = f"Threads {thread.name} ({thread.count} of them)" if thread.count > 1 else f"Thread {thread.name}"
    did = f"ran {thread.ran:.2f} s, had no processor for {thread.queued:.2f} s, waited {thread.waited:.2f} s"
    return f"{name}: {did}" + (f" ({thread.mostly})" if thread.mostly else "")


def _at(where: str) -> str:
    return f", {where}" if where else ""


def symbol_name(function: Function) -> list[str]:
    """What a language server calls it, from its scope to itself: `["ns", "Class", "method"]`; [] for an operator."""
    if "operator" in function.name:
        return []
    bare = re.sub(r"<\u2026>|\{anonymous\}", "", short_cpp(function.name))
    return [part for part in bare.split(" ")[-1].split("::") if part]

