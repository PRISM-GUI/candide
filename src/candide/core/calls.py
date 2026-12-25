"""Which call the caret is in, read from the text alone: a language server is asked only when there is one."""

from __future__ import annotations

import re
from dataclasses import dataclass

_LINES_BACK = 60
_QUOTED = re.compile(r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""")
_CALLED = re.compile(r"(\w+)\s*(?:<[^<>()]*>\s*)?$|[)\]]$")
_NOT_CALLS = frozenset("if elif while for switch catch match return and or not in is with assert yield await".split())


@dataclass(frozen=True)
class OpenCall:
    line: int
    column: int  # of its opening bracket
    name: str  # "" when what is called has none: f()(


def open_call(lines: list[str], line: int, column: int) -> OpenCall | None:
    """The innermost call whose arguments the caret is among; columns count characters.
    simplify: brackets in comments and in strings over several lines count; the server then says there is no call."""
    depth = 0
    for at in range(min(line, len(lines) - 1), max(-1, line - _LINES_BACK), -1):
        text = lines[at][:column] if at == line else lines[at]
        text = _QUOTED.sub(lambda quoted: "x" * len(quoted[0]), text)
        for index in range(len(text) - 1, -1, -1):
            char = text[index]
            if char in ")]}":
                depth += 1
            elif char == ";" and depth == 0:
                return None
            elif char in "([{" and depth > 0:
                depth -= 1
            elif char == "(" and (called := _CALLED.search(text[:index])):
                name = called[1] or ""
                return OpenCall(at, index, name) if name not in _NOT_CALLS else None
    return None


def name_at(text: str, column: int) -> str:
    """The name the caret is in, or right after."""
    return next((found[0] for found in re.finditer(r"[^\W\d]\w*", text) if found.start() <= column <= found.end()), "")
