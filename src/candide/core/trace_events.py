"""Recordings in Chrome's trace format, as the folded text core/profiles.py reads and as the steps they are made of: what PRISM's `prism-trace` writes, clang's
`-ftime-trace`, viztracer, Chrome and Perfetto's exports. https://docs.google.com/document/d/1CvAClvFfyA5R-PhYUmn5OOQtYMH4h6I0nSsKchNAySU"""

from __future__ import annotations

import json
import math
import posixpath
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from typing import NamedTuple

from candide.core.profiles import Step

HEAD = 4096  # bytes that tell such a file from another JSON
_LONGEST = 300
_MOST_STEPS = 200_000  # the longest of them are kept
_DEEPEST = 200  # under way at once; what starts inside is left to them
_SUMMARY = "Total "  # clang's sums, each on a thread of its own: the same time once more
_INCLUDED = "Source"  # clang's name for a header read
_PLACE = re.compile(r"<?((?:[A-Za-z]:)?[^:<>]*[/\\][^:<>]*):(\d+):\d+")


class _Span(NamedTuple):
    start: float  # microseconds
    end: float
    frame: str


class Recording(NamedTuple):
    folded: str  # a line for each stack, its thread first, in microseconds
    steps: list[Step]  # by thread, then by time, in seconds from the first one

    def renamed(self, rename: Callable[[str], str]) -> Recording:
        """`rename` is given many names at once, and changes them line by line."""
        frames = list(dict.fromkeys(step.frame for step in self.steps))
        names = dict(zip(frames, rename("\n".join(frames)).split("\n")))
        return Recording(rename(self.folded), [step._replace(frame=names.get(step.frame, step.frame)) for step in self.steps])


def is_trace(head: bytes) -> bool:
    """Whether a JSON file that starts so is a recording."""
    return b'"traceEvents"' in head or re.match(rb'\s*\[\s*\{[^}]*"ph"\s*:', head) is not None


def read(data: bytes) -> Recording:
    """ValueError when it is no recording."""
    try:
        told = json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError("it is not JSON, or was cut short") from None
    events = told.get("traceEvents") if isinstance(told, dict) else told
    if not isinstance(events, list):
        raise ValueError("it has no traceEvents")
    known = [event for event in events if isinstance(event, dict)]
    names = _thread_names(known)
    threads = [(_clean(names.get(thread, f"thread {thread[1]}")), spans) for thread, spans in _spans(known).items()]
    lines = [f"{name};{';'.join(stack)} {weight:.3f}" for name, spans in threads for stack, weight in _weights(spans).items()]
    return Recording("\n".join(lines), _steps(threads))


def _steps(threads: list[tuple[str, list[_Span]]]) -> list[Step]:
    lasting = [(name, span) for name, spans in threads for span in spans if span.end > span.start]
    first = min((span.start for _name, span in lasting), default=0.0)
    if len(lasting) > _MOST_STEPS:
        shortest = sorted((span.end - span.start for _name, span in lasting), reverse=True)[_MOST_STEPS]
        lasting = [each for each in lasting if each[1].end - each[1].start > shortest]
    steps = [Step(name, (span.start - first) / 1e6, (span.end - first) / 1e6, span.frame) for name, span in lasting]
    return sorted(steps, key=lambda step: (step.thread, step.start, -step.end))


def _thread_names(events: Iterable[dict]) -> dict[tuple, str]:
    return {
        _thread(event): name
        for event in events
        if event.get("ph") == "M" and event.get("name") == "thread_name" and (name := _args(event).get("name")) and isinstance(name, str)
    }


def _thread(event: dict) -> tuple[str, str]:
    return str(event.get("pid", "")), str(event.get("tid", ""))


def _args(event: dict) -> dict:
    args = event.get("args")
    return args if isinstance(args, dict) else {}


def _spans(events: Iterable[dict]) -> dict[tuple, list[_Span]]:
    spans: dict[tuple, list[_Span]] = defaultdict(list)
    opened: dict[tuple, list[tuple[object, float, str]]] = defaultdict(list)  # B or b that wait for their end
    last: dict[tuple, float] = defaultdict(float)
    for event in events:
        kind, thread, at = event.get("ph"), _thread(event), _number(event.get("ts"))
        if at is None or kind not in ("X", "B", "E", "b", "e") or str(event.get("name", "")).startswith(_SUMMARY):
            continue
        last[thread] = max(last[thread], at)
        if kind == "X":
            spans[thread].append(_Span(at, at + (_number(event.get("dur")) or 0.0), _frame(event)))
        elif kind == "B" or kind == "b" and event.get("cat") == _INCLUDED:
            opened[thread].append((_mark(event), at, _frame(event)))
        elif (found := _opening(opened[thread], _mark(event), any_name=kind == "E" and "name" not in event)) is not None:
            _mark_there, start, frame = opened[thread].pop(found)
            spans[thread].append(_Span(start, at, frame))
    for thread, waiting in opened.items():  # still open when the recording ended
        spans[thread] += [_Span(start, last[thread], frame) for _mark_there, start, frame in waiting]
    return spans


def _mark(event: dict) -> tuple:
    return event["ph"].lower() == event["ph"], str(event.get("name")), str(event.get("id"))


def _opening(waiting: list[tuple], mark: tuple, any_name: bool) -> int | None:
    return next((at for at in reversed(range(len(waiting))) if waiting[at][0] == mark or any_name and not waiting[at][0][0]), None)


def _number(value: object) -> float | None:
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e18 and math.isfinite(value)
    return float(value) if is_number else None


def _weights(spans: Iterable[_Span]) -> dict[tuple[str, ...], float]:
    """Each moment goes to all that is under way then, in the order it started: a header clang reads can start in one
    step and outlast it, so this is no plain nesting."""
    weights: dict[tuple[str, ...], float] = defaultdict(float)
    under_way: list[tuple[int, str]] = []
    before = 0.0
    for at, is_start, number, frame in _edges(spans):
        if under_way and at > before:
            weights[tuple(name for _number_there, name in under_way)] += at - before
        before = at
        if is_start and len(under_way) < _DEEPEST:
            under_way.append((number, frame))
        elif not is_start and (number, frame) in under_way:
            under_way.remove((number, frame))
    return weights


def _edges(spans: Iterable[_Span]) -> Iterator[tuple[float, bool, int, str]]:
    """The starts and the ends by time: at one instant the ends first, and of the starts the longest."""
    lasting = sorted((span for span in spans if span.end > span.start), key=lambda span: (span.start, -span.end))
    edges = [(span.start, True, number, span.frame) for number, span in enumerate(lasting)]
    edges += [(span.end, False, number, span.frame) for number, span in enumerate(lasting)]
    return iter(sorted(edges, key=lambda edge: edge[:3]))


def _frame(event: dict) -> str:
    """`name (path:line)` where the recording says the place."""
    name, args = str(event.get("name") or "?"), _args(event)
    file, line, detail = args.get("file"), args.get("line"), args.get("detail")
    if isinstance(detail, str) and detail:
        if name == _INCLUDED:
            path = posixpath.normpath(detail.replace("\\", "/"))
            return f"{_clean(posixpath.basename(path))} ({_clean(path)}:1)"
        if (place := _PLACE.match(detail)) is not None:
            return f"{_clean(name)} ({_clean(posixpath.normpath(place[1]))}:{place[2]})"
        return _clean(f"{name} {detail}")
    if isinstance(file, str) and file and isinstance(line, int) and line > 0:
        return f"{_clean(name)} ({_clean(file)}:{line})"
    return _clean(name)


def _clean(name: str) -> str:
    """For one place in a line of folded text."""
    return " ".join(name.replace(";", ",").split())[:_LONGEST] or "?"
