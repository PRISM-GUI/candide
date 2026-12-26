"""The memory and the processors this program may use: in a container or a service, less than what the system tells."""

from __future__ import annotations

import math
import os
import pathlib
from collections.abc import Iterator

import psutil

_GROUPS = pathlib.Path("/sys/fs/cgroup")  # simplify: Linux's version 2 only; an older system tells the whole machine's
_OWN_GROUP = pathlib.Path("/proc/self/cgroup")


def processors() -> int:
    known = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    return max(1, min([known, *filter(None, map(_processors_of, _groups()))]))


def memory() -> tuple[int, int]:
    """All of it, and what is free, in bytes."""
    whole = psutil.virtual_memory()
    limits = [limit for limit in map(_memory_of, _groups()) if limit is not None]
    return min([whole.total, *(total for total, _ in limits)]), min([whole.available, *(free for _, free in limits)])


def _groups() -> Iterator[pathlib.Path]:
    """The control groups the program is in, from its own up: each may set a limit."""
    named = [line.removeprefix("0::/") for line in _read(_OWN_GROUP).splitlines() if line.startswith("0::/")]
    for name in named[:1]:
        own = _GROUPS / name
        yield from (folder for folder in (own, *own.parents) if folder.is_relative_to(_GROUPS))


def _processors_of(group: pathlib.Path) -> int | None:
    quota, _, period = _read(group / "cpu.max").partition(" ")
    return math.ceil(int(quota) / int(period)) if quota.isdigit() and period.strip().isdigit() and int(period) else None


def _memory_of(group: pathlib.Path) -> tuple[int, int] | None:
    limit, used = _read(group / "memory.max").strip(), _read(group / "memory.current").strip()
    if not (limit.isdigit() and used.isdigit()):
        return None
    lines = (line.partition(" ") for line in _read(group / "memory.stat").splitlines())
    given_back = sum(int(value) for name, _, value in lines if name == "inactive_file" and value.isdigit())  # files kept in memory
    return int(limit), max(0, int(limit) - int(used) + given_back)


def _read(path: pathlib.Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""
