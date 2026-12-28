"""The hover over a span: the warnings under the pointer, then the server's hover.

Positions are (line, UTF-16 column), as the language server and the facts give them.
"""

from candide.core.facts import Fact
from candide.core.told_once import told_once

_SEVERITY_WORDS = {
    "error": "Error",
    "warning": "Warning",
    "information": "Information",
    "info": "Information",
    "hint": "Hint",
}
_SAID_BY = {"meson.build": "build", "build.failures": "test", "pytest.failures": "test"}  # of every build system, by the name of the first
_MARKDOWN_SPECIAL = str.maketrans({char: "\\" + char for char in "\\`*_[]<>"})


def diagnostic_rows(facts: list[Fact]) -> list[dict]:
    return [
        {
            "start_line": fact.location.range.start.line,
            "start_char": fact.location.range.start.character,
            "end_line": fact.location.range.end.line,
            "end_char": fact.location.range.end.character,
            "message": fact.message,
            "severity": (fact.data or {}).get("severity") or "",
            "source": _SAID_BY.get(fact.source, fact.source),
        }
        for fact in told_once(facts)
    ]


def hover_text(
    diagnostics: list[dict],
    line: int,
    column_utf16: int,
    server_hover: str | None,
) -> str | None:
    covering = [row for row in diagnostics if _covers(row, line, column_utf16)]
    warnings = [_warning_line(row) for row in covering]
    if not warnings:
        return server_hover
    head = "\n\n".join(warnings)
    return head if server_hover is None else f"{head}\n\n---\n\n{server_hover}"


def line_text(diagnostics: list[dict], line: int) -> str | None:
    touching = [row for row in diagnostics if _touches(row, line)]
    return "\n\n".join(_warning_line(row) for row in touching) or None


def _touches(row: dict, line: int) -> bool:
    if row["start_line"] > line:
        return False
    ends_before_the_line = row["end_line"] == line and (
        row["end_char"] == 0 and row["end_line"] > row["start_line"]
    )
    return row["end_line"] >= line and not ends_before_the_line


def _covers(row: dict, line: int, column: int) -> bool:
    start = (row["start_line"], row["start_char"])
    end = (row["end_line"], row["end_char"])
    at = (line, column)
    # A zero-width range has no inside to be in, so it counts only at its own position.
    return start <= at < end or start == end == at


def _warning_line(row: dict) -> str:
    severity = _SEVERITY_WORDS.get(row.get("severity") or "", "Information")
    source = f" ({row['source']})" if row.get("source") else ""
    return f"**{severity}**{source}: {row['message'].translate(_MARKDOWN_SPECIAL)}"
