"""Apply a language server's text edits to a file's text."""

import itertools

from candide.core.code_model import TextEdit
from candide.core.location import Position


def apply_edits(text: str, edits: list[TextEdit]) -> str:
    ordered = sorted(
        edits,
        key=lambda edit: (edit.range.start.line, edit.range.start.character),
    )
    for earlier, later in itertools.pairwise(ordered):
        if (earlier.range.end.line, earlier.range.end.character) > (
            later.range.start.line,
            later.range.start.character,
        ):
            raise ValueError("overlapping edits")
    lines = text.split("\n")
    offsets = _line_offsets(lines)
    # last to first, so earlier edits' positions stay valid
    for edit in reversed(ordered):
        start = _offset(lines, offsets, edit.range.start)
        end = _offset(lines, offsets, edit.range.end)
        text = text[:start] + edit.new_text + text[end:]
    return text


def _line_offsets(lines: list[str]) -> list[int]:
    offsets = [0]
    for line in lines[:-1]:
        offsets.append(offsets[-1] + len(line) + 1)
    return offsets


def _offset(lines: list[str], offsets: list[int], position: Position) -> int:
    if position.line >= len(lines):  # LSP: the line after the last is the end of the text
        return offsets[-1] + len(lines[-1])
    return offsets[position.line] + _unit_to_index(
        lines[position.line], position.character
    )


def _unit_to_index(line: str, character: int) -> int:
    # LSP positions count UTF-16 code units; str indexes count code points,
    # and a code point above U+FFFF is two units wide
    index = units = 0
    for char in line:
        if units >= character:
            break
        size = 2 if ord(char) > 0xFFFF else 1
        if units < character < units + size:
            break
        index += 1
        units += size
    return index
