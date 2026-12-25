"""How far a build is, from what it prints: ninja counts its steps, CMake's makefiles say a percentage. Pure."""

from __future__ import annotations

import re
from collections.abc import Sequence

_SAID = re.compile(r"\[\s*(\d{1,7})(?:/(\d{1,7})|%)\] ")


def how_far(lines: Sequence[str]) -> str:
    """By the last line that says it; "" when none does."""
    said = next((match for line in reversed(lines) if (match := _SAID.match(line))), None)
    if said is None:
        return ""
    return f"{said[1]} of {said[2]}" if said[2] else f"{said[1]} %"
