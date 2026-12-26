"""How many files are compiled at the same time: each takes memory, more than a small machine has for one a core."""

from __future__ import annotations

import os
import re
from collections.abc import Iterable

from candide.core import machine

BY_MEMORY = -1  # the setting's value for as many as the free memory holds when a build starts
_ONE_FILE = 2 << 30  # simplify: what a heavy C++ file takes; what this project's own files took would be nearer
_OUT_OF_MEMORY = re.compile(  # as the compilers and linkers say it, or what started them when the system stopped them
    r"Killed signal terminated program|unable to execute command: Killed|rustc.*signal: 9\b|ld terminated with signal 9\b"
    r"|virtual memory exhausted|out of memory allocating|LLVM ERROR: out of memory|compiler is out of heap space"
)


def files_at_once(setting: int) -> int:
    """0: as the program that builds chooses."""
    if setting != BY_MEMORY:
        return setting
    return max(1, min(machine.processors(), machine.memory()[1] // _ONE_FILE))


def ran_out(lines: Iterable[str]) -> bool:
    """A build that failed said that the memory was not enough."""
    return any(map(_OUT_OF_MEMORY.search, lines))


def fewer(setting: int) -> int | None:
    """The setting to try after a build that ran out of memory; None when one file at a time was already too much."""
    ran = files_at_once(setting) or machine.processors()
    if setting != BY_MEMORY and files_at_once(BY_MEMORY) < ran:
        return BY_MEMORY
    return ran // 2 or None


def environment(most: int) -> dict[str, str]:
    """What the build tools that read a variable are told; 0: nothing, each chooses. Meson and Arduino take an argument."""
    if most <= 0:
        return {}
    go = f"{os.environ.get('GOFLAGS', '')} -p={most}".strip()  # the last one counts
    return {"CMAKE_BUILD_PARALLEL_LEVEL": str(most), "CARGO_BUILD_JOBS": str(most), "GOFLAGS": go}
