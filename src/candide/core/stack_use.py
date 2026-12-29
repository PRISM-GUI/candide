"""How deep the stack goes: each file is compiled again for the compiler to say how many bytes each function takes and what it calls, and the
calls are followed. The program compiles several files at once: `python -m candide.core.stack_use FOLDER HOW_MANY`, FOLDER with a
compile_commands.json, where file number 3 leaves `3.ci` (GCC: with the calls) or `3.su` (clang: without).

https://gcc.gnu.org/onlinedocs/gcc/Developer-Options.html (-fcallgraph-info), https://clang.llvm.org/docs/ClangCommandLineReference.html (-fstack-usage)"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace

from candide.core import profiles
from candide.core.profiles import Function, Profile, Row

COMMANDS = "compile_commands.json"
SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".C")
_WAYS = ("-fcallgraph-info=su", "-fstack-usage")  # the first says the calls; clang and GCC before 10 have the second only
_FILE = re.compile(r'graph: \{ title: "([^"]*)"')
_NODE = re.compile(r'node: \{ title: "([^"]*)" label: "(.*)"(?: shape : ellipse)? \}')
_EDGE = re.compile(r'edge: \{ sourcename: "([^"]*)" targetname: "([^"]*)"')
_SIZE = re.compile(r"(\d+) bytes \(([\w,]+)\)")
_LINE = re.compile(r"(.*?):(\d+):(?:\d+:)?(.+)\t(\d+)\t([\w,]+)")
_GUARD = frozenset({"__stack_chk_fail", "__stack_chk_fail_local"})  # the compiler's own, in most functions on Ubuntu: it ends the program
_UNBOUNDED = "dynamic"  # an array whose length is known when it runs; "dynamic,bounded" is not
_MOST_CHAINS = 20
_LONGEST_TYPES = 60
_MOST_SAID = 10  # lines of a file that does not compile


@dataclass(frozen=True)
class Frame:
    name: str  # as it is written; that of the linker when the compiler says no other
    symbol: str  # the linker's
    path: str
    line: int
    own: int
    is_bounded: bool = True
    calls: frozenset[str] = frozenset()  # keys of others


@dataclass(frozen=True)
class Depth:
    bytes: int
    is_least: bool  # more than that: it calls what is not known, or itself
    through: str = ""  # the key of the call that goes the deepest


@dataclass
class _Reading:
    frames: dict[str, Frame] = field(default_factory=dict)
    calls: dict[str, set[str]] = field(default_factory=dict)


# What compilers say


def read_calls(text: str, number: int, folder: str) -> dict[str, Frame]:
    """A `.ci` of GCC. What only this file sees is told from its namesakes by the file's `number`."""
    found, own = _Reading(), ""

    def key(title: str) -> str:
        return f"{number}:{title[len(own):]}" if own and title.startswith(own) else title

    for line in text.splitlines():
        if match := _EDGE.match(line):
            if match[2] not in _GUARD:
                found.calls.setdefault(key(match[1]), set()).add(key(match[2]))
        elif match := _FILE.match(line):
            own = f"{match[1]}:"
        elif (match := _NODE.match(line)) and (size := _SIZE.search(match[2])):
            name, place, *_ = match[2].split("\\n")
            path, line_number = _place(place, folder)
            symbol = match[1].removeprefix(own)
            found.frames[key(match[1])] = Frame(name, symbol, path, line_number, int(size[1]), size[2] != _UNBOUNDED)
    return {each: replace(frame, calls=frozenset(found.calls.get(each, ()))) for each, frame in found.frames.items()}


def read_frames(text: str, number: int, folder: str) -> dict[str, Frame]:
    """A `.su`: no calls."""
    found = {}
    for match in filter(None, map(_LINE.fullmatch, text.splitlines())):
        path = os.path.normpath(os.path.join(folder, match[1]))
        found[f"{number}:{match[3]}"] = Frame(match[3], match[3], path, int(match[2]), int(match[4]), match[5] != _UNBOUNDED)
    return found


def _place(said: str, folder: str) -> tuple[str, int]:
    path, line, _column = [*said.rsplit(":", 2), "", ""][:3]
    return (os.path.normpath(os.path.join(folder, path)), int(line)) if line.isdecimal() else ("", 0)


def merged(files: Iterable[Mapping[str, Frame]]) -> dict[str, Frame]:
    """A function that several files make, as a template: with the most it takes."""
    found: dict[str, Frame] = {}
    for frames in files:
        for key, frame in frames.items():
            if key not in found or frame.own > found[key].own:
                found[key] = frame
    return found


# Following the calls


def depths(frames: Mapping[str, Frame]) -> dict[str, Depth]:
    # simplify: of functions that call each other in a circle, some are given less than the longest way round. All are marked as "at least".
    found: dict[str, Depth] = {}
    for start in frames:
        path = {} if start in found else {start: iter(frames[start].calls)}
        while path:
            key, calls = next(reversed(path.items()))
            deeper = next((each for each in calls if each in frames and each not in found and each not in path), None)
            if deeper is not None:
                path[deeper] = iter(frames[deeper].calls)
            else:
                del path[key]
                found[key] = _depth(frames[key], found)
    return found


def _depth(frame: Frame, found: Mapping[str, Depth]) -> Depth:
    """`found`: of all it calls, but for what is not known and what called it."""
    known = [(found[each], each) for each in sorted(frame.calls) if each in found]
    deepest, through = max(known, key=lambda each: each[0].bytes, default=(Depth(0, False), ""))
    is_least = not frame.is_bounded or len(known) < len(frame.calls) or any(depth.is_least for depth, _each in known)
    return Depth(frame.own + deepest.bytes, is_least, through)


def of_program(frames: Mapping[str, Frame], symbols: Collection[str]) -> dict[str, Frame]:
    """Those the linker kept; all of them when it says nothing of them."""
    kept = {key: frame for key, frame in frames.items() if frame.symbol in symbols or f"_{frame.symbol}" in symbols}
    return kept or dict(frames)


def _starts(frames: Mapping[str, Frame], found: Mapping[str, Depth]) -> list[str]:
    """What nothing calls by its name: `main`, the interrupts, the tasks. The deepest first."""
    called = {each for key, frame in frames.items() for each in frame.calls if each != key}
    starts = [key for key in frames if key not in called or frames[key].symbol == "main"] or list(frames)
    return sorted(starts, key=lambda key: (-found[key].bytes, key))


def stack_profile(title: str, frames: Mapping[str, Frame], note: str = "") -> Profile:
    """Each box is as wide as the stack from there down; the rows have every function."""
    found = depths(frames)
    weights = {}
    functions = {key: Function(short_name(frame.name), frame.path, frame.line) for key, frame in frames.items()}
    for start in _starts(frames, found)[:_MOST_CHAINS]:
        for chain in _chain(start, found):
            weights[tuple(functions[key] for key in chain)] = float(frames[chain[-1]].own)
    drawn = profiles.of_weights(weights, title, "bytes", note)
    most = max((depth.bytes for depth in found.values()), default=0)
    labels = profiles.labels_of(functions.values())
    deepest = {functions[key]: key for key in sorted(frames, key=lambda key: found[key].bytes)}  # of those with one name, the deepest
    rows = [
        Row(labels[function], function, frames[key].own, found[key].bytes, found[key].bytes / (most or 1), found[key].is_least)
        for function, key in deepest.items()
    ]
    return replace(
        drawn,
        stacks=tuple((tuple(labels[drawn.functions[label]] for label in stack), weight) for stack, weight in drawn.stacks),
        functions={label: function for function, label in labels.items()},
        rows=tuple(sorted(rows, key=lambda row: (-row.total, -row.own, row.label))),
        total=most,
    )


def short_name(name: str) -> str:
    """GCC says `int n::f(char)`, and `T n::f(T) [with T = int]`."""
    bare, given, types = name.partition(" [with ")
    said = bare if "operator" in bare else profiles.short_cpp(bare).rsplit(" ", 1)[-1]
    return f"{said}{given}{types}" if len(types) <= _LONGEST_TYPES else said


def _chain(start: str, found: Mapping[str, Depth]) -> Iterable[tuple[str, ...]]:
    chain: tuple[str, ...] = ()
    key = start
    while key and key not in chain:
        chain = (*chain, key)
        yield chain
        key = found[key].through


# Compiling


def _compiled(number: int, entry: dict, folder: str) -> list[str]:
    """What went wrong, when it did."""
    out = os.path.join(folder, f"{number}.s")
    said: list[str] = []
    for way in _WAYS:
        argv = [*entry["arguments"], "-fno-lto", way, "-S", "-o", out]
        ended = subprocess.run(argv, cwd=entry["directory"], capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False)
        pathlib.Path(out).unlink(missing_ok=True)
        if ended.returncode == 0:
            return []
        said = ended.stderr.splitlines()[:_MOST_SAID]
    return [f"{os.path.basename(entry['file'])} does not compile alone:", *said]


def run_all(folder: str, at_once: int, say=print) -> None:
    entries = json.loads((pathlib.Path(folder) / COMMANDS).read_text(encoding="utf-8"))
    with ThreadPoolExecutor(at_once) as pool:
        running = {pool.submit(_said, number, entry, folder): entry for number, entry in enumerate(entries)}
        for count, done in enumerate(as_completed(running), 1):
            say("\n".join([f"[{count}/{len(running)}] {os.path.basename(running[done]['file'])}", *done.result()]), flush=True)


def _said(number: int, entry: dict, folder: str) -> list[str]:
    try:
        return _compiled(number, entry, folder)
    except OSError as error:
        return [f"{os.path.basename(entry['file'])}: {error}"]


if __name__ == "__main__":
    run_all(sys.argv[1], int(sys.argv[2]))
