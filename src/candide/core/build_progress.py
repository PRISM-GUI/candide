"""How far a build or a run of tests is, from what it prints: ninja counts its steps, CMake's makefiles and pytest say a percentage. Pure."""

from __future__ import annotations

import re
from collections.abc import Sequence

from candide.core.ansi import strip_ansi

_SAID = re.compile(r"\[\s*(\d{1,7})(?:/(\d{1,7})|%)\] ")
_TESTED = re.compile(r" *(\d{1,7})/(\d{1,7}) (?=.*\S {3,}\S|Test +#)")  # of `meson test` and ctest, that run once all is built
_OF_PYTEST = re.compile(r"\s\[\s*(\d{1,3})%\]\s*$")


def how_far(lines: Sequence[str]) -> str:
    """By the last line that says it; "" when none does."""
    said = next((match for line in reversed(lines) if (match := _SAID.match(line) or _TESTED.match(line))), None)
    if said is None:
        return ""
    return f"{said[1]} of {said[2]}" if said[2] else f"{said[1]} %"


def how_far_tests(lines: Sequence[str]) -> str:
    """The same of pytest, that ends its lines with it."""
    said = next((match for line in reversed(lines) if (match := _OF_PYTEST.search(strip_ansi(line)))), None)
    return f"{said[1]} %" if said else ""
