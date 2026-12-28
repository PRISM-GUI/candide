"""What an editor lets Candide do instead of its own keys. Those a PRISM older than 0.1.16 does not have do nothing;
without the keys themselves there is no Neovim mode (`there`).

`Document.set_key_handler(handler)`: `handler(kind, value)` before menus, Tab and the editor; kind is "key" (a name as in a
shortcut: "Ctrl+D", "Esc"), "text" (what was typed) or "paste"; True when it takes it."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from prism._prism_ext import BoundDocument

Handler = Callable[[str, str], bool]


def there() -> bool:
    return hasattr(BoundDocument, "set_key_handler")


def take(document, handler: Handler) -> None:
    document.set_key_handler(handler)


def give_back(document) -> None:
    document.set_key_handler(None)
    shape(document, "bar")


def shape(document, name: str) -> None:
    """The caret's: "bar", "block" or "underline"."""
    if hasattr(document, "set_caret_shape"):
        document.set_caret_shape(name)


def complete(document, members: tuple[str, ...] = ()) -> None:
    """The completions of the word at the caret, as after a typed letter; after one of `members` there is none yet."""
    line, byte = document.caret
    before = document.text.split("\n")[line].encode()[:byte].decode(errors="ignore")
    document.complete(before.endswith(members))


def select(document, ranges: list) -> None:
    """Several selections, each (anchor, caret), the main one last."""
    if hasattr(document, "set_selections"):
        document.set_selections(ranges)


def in_sight(document) -> tuple[int, int] | None:
    """The first line wholly in sight, and how many."""
    return tuple(document.visible_lines) if hasattr(document, "visible_lines") else None


def scroll(document, top: int) -> None:
    if hasattr(document, "scroll_to_line"):
        document.scroll_to_line(top, "top")


def step_document(document, places: list[int], forward: bool, what: str) -> str | None:
    """To the next of `places` after the caret, or the one before; None once there, else what the status bar says."""
    caret = document.caret[0]
    ahead = (at for at in places if at > caret) if forward else (at for at in reversed(places) if at < caret)
    if (place := next(ahead, None)) is None:
        return f"No {what} {'below' if forward else 'above'}"
    document.jump_to(place, 0)
    return None


@contextlib.contextmanager
def undone_apart(document):
    """One edit of the window's own: Ctrl+Z takes it back alone, not with what was typed before it or is after."""
    document.break_undo_group()
    try:
        yield
    finally:
        document.break_undo_group()
