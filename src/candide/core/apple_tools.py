"""Programs of Xcode or of Apple's command line tools: not on the PATH, xcrun says where they are."""

from __future__ import annotations

import os
import pathlib
import subprocess
from functools import lru_cache

_DEVELOPER = ("/Library/Developer/CommandLineTools", "/Applications/Xcode.app", "/var/db/xcode_select_link")
_SECONDS = 30


def find(program: str) -> str | None:
    """None without Apple's tools too: xcrun would then open a window that asks to install them."""
    there = tuple(map(_written_at, _DEVELOPER))
    return _asked_of_xcrun(program, there) if any(there) else None


@lru_cache(maxsize=16)
def _asked_of_xcrun(program: str, _there: tuple[int, ...]) -> str | None:
    """Asked again only once Apple's tools were installed, updated or chosen."""
    try:
        said = subprocess.run(["/usr/bin/xcrun", "--find", program], capture_output=True, text=True, check=False, timeout=_SECONDS, cwd="/")
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = pathlib.Path(said.stdout.strip())
    return str(found) if said.returncode == 0 and found.is_absolute() and os.access(found, os.X_OK) else None


def _written_at(place: str) -> int:
    try:
        return os.stat(place).st_mtime_ns
    except OSError:
        return 0
