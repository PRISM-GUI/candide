"""Terminal escapes: what tools are asked to print, and how to take it out again."""

import re

COLOUR_ENV = {"CLICOLOR_FORCE": "1", "FORCE_COLOR": "1", "PY_COLORS": "1", "PYTHON_COLORS": "1"}

_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def strip_ansi(line: str) -> str:
    """The text of `line` without CSI and OSC sequences, after its last carriage return
    (a progress bar redraws itself that way)."""
    return _ESCAPES.sub("", line.rsplit("\r", 1)[-1])
