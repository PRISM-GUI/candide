"""Apply a language server's text edits to a file's text."""

import collections
import itertools
from collections.abc import Iterable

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


def still_fit(edits: Iterable[TextEdit], old: str, new: str, line: int) -> bool:
    """Whether they are all above `line`, where the text is as it was."""
    last = max((edit.range.end.line + (edit.range.end.character > 0) for edit in edits), default=0)
    return last <= line and old.split("\n", last)[:last] == new.split("\n", last)[:last]


_READ_LINES = 5000  # a long file is indented as its beginning is


def indentation_found(text: str) -> tuple[int, bool] | None:
    """How `text` is indented: the width of a step, and whether with spaces. The most common step in
    from one line to the next; None when nothing tells."""
    steps, tabs, spaces, before = collections.Counter(), 0, 0, 0
    for line in text.split("\n", _READ_LINES)[:_READ_LINES]:
        code = line.lstrip(" \t")
        if not code:
            continue
        margin = line[: len(line) - len(code)]
        tabs, spaces = tabs + margin.startswith("\t"), spaces + margin.startswith(" ")
        width = len(margin)
        if "\t" not in margin and 2 <= width - before <= 8:
            steps[width - before] += 1
        before = width
    if tabs > spaces:
        return 4, False
    return (steps.most_common(1)[0][0], True) if steps else None


def changed_span(old: str, new: str):
    """The one range of `old` ((block, byte), (block, byte)) whose replacement gives `new`, and that
    replacement: what the text keeps at both ends left alone. None when nothing changed."""
    if old == new:
        return None
    start = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
    room = min(len(old), len(new)) - start
    tail = next((i for i in range(room) if old[-1 - i] != new[-1 - i]), room)
    return _block_byte(old, start), _block_byte(old, len(old) - tail), new[start : len(new) - tail]


def _block_byte(text: str, index: int) -> tuple[int, int]:
    line_start = text.rfind("\n", 0, index) + 1
    return text.count("\n", 0, index), len(text[line_start:index].encode("utf-8"))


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
