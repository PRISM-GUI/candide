"""How many files are compiled at the same time: each takes memory, more than a small machine has for one a core."""

from __future__ import annotations

import os


def environment(most: int) -> dict[str, str]:
    """What the build tools that read a variable are told; 0: nothing, each chooses. Meson and Arduino take an argument."""
    if most <= 0:
        return {}
    go = f"{os.environ.get('GOFLAGS', '')} -p={most}".strip()  # the last one counts
    return {"CMAKE_BUILD_PARALLEL_LEVEL": str(most), "CARGO_BUILD_JOBS": str(most), "GOFLAGS": go}
