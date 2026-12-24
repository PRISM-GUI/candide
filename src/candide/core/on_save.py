"""What a project's .editorconfig asks of a file when it is saved."""

from __future__ import annotations

from candide.core.code_model import TextEdit
from candide.core.location import Position, Range


def tidied(path: str, text: str, said: dict[str, str]) -> list[TextEdit]:
    """`said`: what `editorconfig` found of `path`. Its lines end in "\\n", as in the editor."""
    lines = text.split("\n")
    edits = []
    if said.get("trim_trailing_whitespace") == "true":
        for number, line in enumerate(lines):
            kept = line.rstrip(" \t")
            if kept != line:
                edits.append(_edit(path, (number, kept), (number, line), ""))
    last = lines[-1]
    if said.get("insert_final_newline") == "true" and last.strip(" \t"):
        if edits and edits[-1].range.start.line == len(lines) - 1:  # its spaces go: the new line takes their place
            edits[-1] = _edit(path, (len(lines) - 1, last.rstrip(" \t")), (len(lines) - 1, last), "\n")
        else:
            edits.append(_edit(path, (len(lines) - 1, last), (len(lines) - 1, last), "\n"))
    return edits


def _edit(path: str, start: tuple[int, str], end: tuple[int, str], new: str) -> TextEdit:
    """`start`, `end`: a line, and what is before the place on it."""
    return TextEdit(path, Range(_at(*start), _at(*end)), new)


def _at(line: int, before: str) -> Position:
    return Position(line, len(before.encode("utf-16-le", "surrogatepass")) // 2)
