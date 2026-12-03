"""Rename symbol (F2): the word to rename, and a server's edits shaped for the window."""

from candide.ui.editor_lsp import byte_position


def _in_word(char: str) -> bool:
    return char.isalnum() or char == "_"


def word_at(line: str, byte: int) -> str:
    """The identifier around a caret at `byte` (UTF-8) in `line`, or "" between words."""
    at = len(line.encode()[:byte].decode(errors="ignore"))
    start, end = at, at
    while start > 0 and _in_word(line[start - 1]):
        start -= 1
    while end < len(line) and _in_word(line[end]):
        end += 1
    return line[start:end]


def by_file(edits: list) -> dict[str, list]:
    files: dict[str, list] = {}
    for edit in edits:
        files.setdefault(edit.path, []).append(edit)
    return files


def uniform_ranges(text: str, edits: list):
    """(new text, byte ranges) when every edit puts the same one-line text within one line: what an open
    document replaces as one undo step. None otherwise."""
    texts = {edit.new_text for edit in edits}
    if len(texts) != 1 or "\n" in next(iter(texts)):
        return None
    if any(edit.range.start.line != edit.range.end.line for edit in edits):
        return None
    ranges = [
        (byte_position(text, edit.range.start), byte_position(text, edit.range.end))
        for edit in edits
    ]
    return edits[0].new_text, ranges


def _count(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def rename_summary(edits: list) -> str:
    return f"Renamed {_count(len(edits), 'place')} in {_count(len(by_file(edits)), 'file')}"
