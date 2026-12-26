"""The tables of a Markdown page with their columns one under the other. The words stay as they are, and so does what the page shows."""

from __future__ import annotations

import re
import unicodedata

_RULE = re.compile(r"^:?-+:?$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_WIDEST = 200  # a table wider than that stays as it is written


def aligned(text: str) -> str:
    lines = text.split("\n")
    made: list[str] = []
    fence = ""
    at = 0
    while at < len(lines):
        found = _FENCE.match(lines[at])
        if found and (not fence or (found[1].startswith(fence) and not found[2].strip())):
            fence = "" if fence else found[1]
        table = _table_at(lines, at) if not fence else []
        made += _drawn(table) if table else [lines[at]]
        at += len(table) or 1
    return "\n".join(made)


def _table_at(lines: list[str], at: int) -> list[str]:
    """The lines of the table whose heads are at `at`; none when it is no table."""
    if at + 1 >= len(lines) or "|" not in lines[at] or _is_code(lines[at]):
        return []
    heads, rule = _cells(lines[at]), _cells(lines[at + 1])
    if len(heads) != len(rule) or not all(map(_RULE.match, rule)) or "|" not in lines[at + 1]:
        return []
    end = at + 2
    while end < len(lines) and "|" in lines[end]:
        end += 1
    return lines[at:end]


def _is_code(line: str) -> bool:
    return line.startswith(("    ", "\t"))


def _cells(line: str) -> list[str]:
    """A bar after a backslash parts nothing, inside code too, as on GitHub."""
    bare = line.strip().removeprefix("|")
    parts = re.split(r"(?<!\\)\|", bare)
    if len(parts) > 1 and not parts[-1].strip():
        parts.pop()
    return [part.strip() for part in parts]


def _drawn(lines: list[str]) -> list[str]:
    margin = lines[0][: len(lines[0]) - len(lines[0].lstrip())]
    rows = [_cells(line) for line in lines]
    count = len(rows[0])
    if any(len(row) > count for row in rows):
        return lines  # what is past the heads is not shown: it is for the one who writes to see
    rows = [row + [""] * (count - len(row)) for row in rows]
    rule = rows[1]
    widths = [max(3, *(_width(row[column]) for row in (rows[0], *rows[2:]))) for column in range(count)]
    if sum(widths) + 3 * count > _WIDEST:
        return lines
    rows[1] = [_ruled(cell, width) for cell, width in zip(rule, widths)]
    return [f"{margin}| {' | '.join(_padded(cell, width, side) for cell, width, side in zip(row, widths, rule))} |" for row in rows]


def _ruled(cell: str, width: int) -> str:
    left, right = cell.startswith(":"), cell.endswith(":")
    return ":" * left + "-" * (width - left - right) + ":" * right


def _padded(cell: str, width: int, rule: str) -> str:
    room = " " * (width - _width(cell))
    return room + cell if rule.endswith(":") and not rule.startswith(":") else cell + room


def _width(text: str) -> int:
    """In columns of a fixed-width font."""
    return sum(0 if unicodedata.combining(letter) else 2 if unicodedata.east_asian_width(letter) in "WF" else 1 for letter in text)
