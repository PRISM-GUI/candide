"""PRISM's names of keys as Neovim's (`:help key-notation`), and which ones Neovim has while an editor has the keyboard."""

from __future__ import annotations

from collections.abc import Collection

from candide.core.keys import first_of_two

_NAMED = {
    "Esc": "Esc", "Enter": "CR", "Backspace": "BS", "Delete": "Del", "Tab": "Tab", "Insert": "Insert", "Left": "Left",
    "Right": "Right", "Up": "Up", "Down": "Down", "Home": "Home", "End": "End", "PgUp": "PageUp", "PgDown": "PageDown",
}
# Ctrl with the others: S saves, P goes to a file, Q quits, Z undoes in Candide; Vim has other keys for what it does with them.
_WITH_CTRL = {*"ABCDEFGHIJKLMNORTUVWXY[]\\^", "Left", "Right", "Home", "End"}
_IN_COMMAND_LINE = {*_WITH_CTRL, "P"}  # the command before
_TYPING = ("i", "R", "c")


def is_typing(mode: str) -> bool:
    return mode.startswith(_TYPING)


def for_neovim(key: str, mode: str, own: Collection[str] = ()) -> str | None:
    """What `nvim_input` takes for `key` in a mode (`:help mode()`); None when the key is Candide's: it has no
    meaning in Vim, the user gave it to an action (`own`), or it pastes."""
    *held, name = [*key[:-2].split("+"), "+"] if key.endswith("++") else key.split("+")
    if key in own or (key == "Ctrl+V" and is_typing(mode)):
        return None
    if held in ([], ["Shift"]):
        return f"<{'S-' if held else ''}{_NAMED[name]}>" if name in _NAMED else None
    if held == ["Ctrl"] and name in (_IN_COMMAND_LINE if mode.startswith("c") else _WITH_CTRL):
        return f"<C-{_NAMED.get(name, name.lower())}>"
    return None


def kept(keys: Collection[str]) -> set[str]:
    """The keys the user gave to actions; the first one, of two in a row."""
    return {first_of_two(key) or key for key in keys if key}


def typed(text: str) -> str:
    """Text as `nvim_input` takes it."""
    return text.replace("<", "<lt>")
