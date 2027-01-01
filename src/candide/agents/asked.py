"""How a command that waits for the user's approval reads: a line, and the whole of what a line has no room for. Pure."""

from __future__ import annotations

import textwrap
from collections.abc import Mapping


def approval_line(command: str, arguments: Mapping[str, object]) -> str:
    """The short arguments first: a long one never hides where a command goes. Of a text of several lines, the first one:
    `approval_whole` has it all."""
    told = {name: _first_line(value) for name, value in arguments.items()}
    ordered = dict(sorted(told.items(), key=lambda item: len(str(item[1]))))
    return f"{command} {ordered}" if ordered else command


def approval_whole(arguments: Mapping[str, object]) -> str:
    """The texts of several lines, each under its name and set in from it, so that none can pass for the next one; "" when
    the line says it all."""
    return "\n\n".join(f"{name}:\n{textwrap.indent(value, '  ', lambda _line: True)}" for name, value in arguments.items() if _is_long(value))


def _is_long(value: object) -> bool:
    return isinstance(value, str) and "\n" in value.strip("\n")


def _first_line(value: object) -> object:
    return f"{value.strip(chr(10)).partition(chr(10))[0]} \u2026" if _is_long(value) else value
