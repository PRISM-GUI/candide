"""How many files are compiled at the same time: each takes memory, more than a small machine has for one a core."""

from __future__ import annotations

import os

import psutil

BY_MEMORY = -1  # the setting's value for as many as the free memory holds when a build starts
_ONE_FILE = 2 << 30  # simplify: what a heavy C++ file takes; what this project's own files took would be nearer


def files_at_once(setting: int) -> int:
    """0: as the program that builds chooses."""
    if setting != BY_MEMORY:
        return setting
    return max(1, min(os.cpu_count() or 1, psutil.virtual_memory().available // _ONE_FILE))


def environment(most: int) -> dict[str, str]:
    """What the build tools that read a variable are told; 0: nothing, each chooses. Meson and Arduino take an argument."""
    if most <= 0:
        return {}
    go = f"{os.environ.get('GOFLAGS', '')} -p={most}".strip()  # the last one counts
    return {"CMAKE_BUILD_PARALLEL_LEVEL": str(most), "CARGO_BUILD_JOBS": str(most), "GOFLAGS": go}
