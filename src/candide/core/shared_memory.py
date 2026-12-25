"""How much of a process's memory is another's too. Linux tells its share of each page (Pss), but walks all its pages for
that: 20 us for each MB, a thousand times what its size alone takes. So: the largest first, a little at each reading,
and what was found is taken off for a while."""

from __future__ import annotations

import time
from collections.abc import Iterable

COUNTED_IN_EACH = "memory programs share is counted in each"  # said where the system does not tell

_WORTH = 20_000_000  # bytes: a smaller process is not looked at
_AGAIN = 60.0  # seconds a finding is good for
_BUDGET = 0.03  # seconds for one reading, which comes every 3 seconds


class SharedMemory:
    def __init__(self, folder: str = "/proc") -> None:
        self._folder = folder
        self._found: dict[tuple[int, float], tuple[int, float]] = {}  # bytes that are others', and when it was looked at

    def look(self, now: float, sizes: Iterable[tuple[int, float, int]]) -> None:
        """`sizes`: (pid, start, bytes) of every process there is."""
        large = {(pid, started): size for pid, started, size in sizes if size >= _WORTH}
        self._found = {key: found for key, found in self._found.items() if key in large}
        old = [key for key in large if key not in self._found or now - self._found[key][1] >= _AGAIN]
        give_up = time.perf_counter() + _BUDGET
        for key in sorted(old, key=lambda key: (key in self._found, -large[key])):
            self._found[key] = (self._of_others(key[0]), now)
            if time.perf_counter() > give_up:
                return

    def own(self, pid: int, started: float, size: int) -> int:
        """Of `size` bytes, those that are its own, with its share of the others."""
        return max(0, size - self._found.get((pid, started), (0, 0.0))[0])

    def _of_others(self, pid: int) -> int:
        try:
            with open(f"{self._folder}/{pid}/smaps_rollup", encoding="ascii", errors="replace") as file:
                said = {name: value.split() for name, _colon, value in (line.partition(":") for line in file)}
            return max(0, int(said["Rss"][0]) - int(said["Pss"][0])) * 1024
        except (OSError, KeyError, IndexError, ValueError):  # it ended, is another user's, or the system does not tell
            return 0
