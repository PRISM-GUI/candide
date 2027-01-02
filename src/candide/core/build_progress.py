"""How far a build or a run of tests is, from what it prints: ninja counts its steps, CMake's makefiles and pytest say a percentage. Pure."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from candide.core.ansi import strip_ansi

_SAID = re.compile(r"\[\s*(\d{1,7})(?:/(\d{1,7})|%)\] ")
_TESTED = re.compile(r" *(\d{1,7})/(\d{1,7}) (?=.*\S {3,}\S|Test +#)")  # of `meson test` and ctest, that run once all is built
_OF_PYTEST = re.compile(r"\s\[\s*(\d{1,3})%\]\s*$")


class HowFar(NamedTuple):
    text: str
    part: float  # of 1


def how_far(lines: Sequence[str]) -> HowFar | None:
    """By the last line that says it."""
    return next((_counted(*match.groups()) for line in reversed(lines) if (match := _SAID.match(line) or _TESTED.match(line)) and match[2] != "0"), None)


def how_far_tests(lines: Sequence[str]) -> HowFar | None:
    """The same of pytest, that ends its lines with it."""
    return next((_counted(match[1]) for line in reversed(lines) if (match := _OF_PYTEST.search(strip_ansi(line)))), None)


def _counted(done: str, total: str | None = None) -> HowFar:
    return HowFar(f"{done} of {total}" if total else f"{done} %", min(1.0, int(done) / int(total or 100)))
