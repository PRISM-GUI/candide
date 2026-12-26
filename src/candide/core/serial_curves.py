"""The numbers a board writes on its serial port, as curves: "temperature:21.3,humidity:40" or "21.3 40", a line at a time."""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Iterable

KEPT = 1000  # values of a curve
MOST_CURVES = 8
_LONGEST = 400  # characters of a line that is looked at
_UNNAMED = "value"
_VALUE = re.compile(
    r"\s*(?:(?P<name>[^\W\d][\w ./-]{0,40}?)\s*[:=]\s*)?"
    r"(?P<number>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|nan|[-+]?inf)"
    r"(?:\s*(?:[^\W\d_]|[%°µ])(?:[^\W\d_]|/){0,5}[\d²³]?)?"
    r"(?:\s*[,;|]\s*|\s+|$)",
    re.IGNORECASE,
)


def numbers(line: str) -> dict[str, float]:
    """By their names, or their places in the line. None when the line says anything else."""
    line = line.strip()
    if len(line) > _LONGEST:
        return {}
    found: list[tuple[str, float]] = []
    at = 0
    while at < len(line):
        value = _VALUE.match(line, at)
        if value is None:
            return {}
        found.append((value["name"] or "", float(value["number"])))
        at = value.end()
    alone = len(found) == 1
    named = {name or (_UNNAMED if alone else str(place)): number for place, (name, number) in enumerate(found, 1)}
    return {name: number for name, number in named.items() if math.isfinite(number)}


class Curves:
    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self._curves: dict[str, deque[tuple[int, float]]] = {}
        self._lines = 0
        self.begin()

    def begin(self) -> None:
        """The port was opened, in the middle of a line maybe: the next one is left out."""
        self._cut = True

    def add(self, lines: Iterable[str]) -> bool:
        """Whether a value came."""
        before = self._lines
        for line in lines:
            if self._cut:
                self._cut = False
            elif found := numbers(line):
                self._lines += 1
                self._keep(found)
        return self._lines > before

    def _keep(self, found: dict[str, float]) -> None:
        for name, number in found.items():
            if name in self._curves or len(self._curves) < MOST_CURVES:
                self._curves.setdefault(name, deque(maxlen=KEPT)).append((self._lines, number))

    def series(self) -> list[tuple[str, list[int], list[float]]]:
        """Name, places among the lines with numbers, values."""
        return [(name, [at for at, _ in points], [number for _, number in points]) for name, points in self._curves.items() if len(points) > 1]
