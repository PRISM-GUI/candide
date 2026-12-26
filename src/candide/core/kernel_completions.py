"""What a kernel says could go at the caret (`Session.complete`), read. It knows what is there now: the columns of a table, the
keys of a dictionary, what a cell made with `setattr`. The answers are untrusted."""

import json
import re

from candide.core.code_model import Completion
from candide.core.location import Position, Range

_LONGEST = 200
_UNSAID = (None, "<unknown>", "")


def read(text: str, code: str, at: int) -> list[Completion]:
    """`code`, and the caret's character in it, are what was asked about."""
    try:
        said = json.loads(text)
        start, end = said["start"], said["end"]
        if not 0 <= start <= at <= end <= len(code):
            return []
        start, before = _after_the_object(code[start:at], start)
        replaces = Range(_place(code, start), _place(code, end))
        return [
            Completion(name.removeprefix(before), detail="" if kind in _UNSAID else str(kind)[:_LONGEST], replaces=replaces)
            for name, kind in zip(said["names"], said["types"]) if len(name) <= _LONGEST and "\n" not in name
        ]
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return []


def _after_the_object(typed: str, start: int) -> tuple[int, str]:
    """`table.pri` (`table$pri` in R) becomes `table.price` for some kernels, `pri` becomes `price` for others: the second is what is listed."""
    before = re.match(r"(?s:.*[.$])?", typed)[0]
    return start + len(before), before


def _place(code: str, at: int) -> Position:
    line = code.rfind("\n", 0, at) + 1
    return Position(code.count("\n", 0, at), len(code[line:at].encode("utf-16-le")) // 2)
