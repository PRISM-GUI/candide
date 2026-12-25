"""What changed from one text to another, as the language server protocol tells it to a server that follows edits. Pure."""

from __future__ import annotations

from collections.abc import Callable

from lsprotocol import types


def text_change(old: str, new: str) -> types.TextDocumentContentChangePartial | types.TextDocumentContentChangeWholeDocument:
    """The part between what both begin and end with. The whole text when lines may be counted otherwise than here."""
    if "\r" in old:
        return types.TextDocumentContentChangeWholeDocument(text=new)
    shorter = min(len(old), len(new))
    begin = _most(shorter, lambda size: old.startswith(new[:size]))
    end = _most(shorter - begin, lambda size: old.endswith(new[len(new) - size :]))
    place = types.Range(_position(old, begin), _position(old, len(old) - end))
    return types.TextDocumentContentChangePartial(range=place, text=new[begin : len(new) - end])


def _most(limit: int, same: Callable[[int], bool]) -> int:
    """The largest size up to `limit` that is the `same`, as each smaller one is: a few comparisons, even of a long text."""
    low, high = 0, limit
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if same(middle) else (low, middle - 1)
    return low


def _position(text: str, at: int) -> types.Position:
    line_start = text.rfind("\n", 0, at) + 1
    return types.Position(text.count("\n", 0, at), len(text[line_start:at].encode("utf-16-le")) // 2)
