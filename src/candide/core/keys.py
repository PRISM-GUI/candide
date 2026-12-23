"""Which key does what: Candide's own keys, a preset's over them, then the user's.

An action is a menu item's id or a command's name. When a layer gives a key to an action, the
action a layer below gave it to loses it: a key never means two things."""

from __future__ import annotations

import pathlib
import re
import tomllib
from collections.abc import Collection, Mapping

_FOLDER = pathlib.Path(__file__).resolve().parent.parent / "keymaps"
_MODIFIERS = {"ctrl": "Ctrl", "cmd": "Ctrl", "alt": "Alt", "option": "Alt", "shift": "Shift"}
_NAMED = {
    name.lower(): name
    for name in ("Delete", "Backspace", "Enter", "Esc", "Tab", "Space", "Home", "End",
                 "PgUp", "PgDown", "Left", "Right", "Up", "Down", *(f"F{n}" for n in range(1, 13)))
} | {"pageup": "PgUp", "pagedown": "PgDown", "pgdn": "PgDown", "escape": "Esc"}
# What the text editor does with a key whatever the menus say.
_EDITING = {
    f"Ctrl+{shift}{key}"
    for key in ("A", "C", "V", "X", "Y", "Z", "Left", "Right", "Up", "Down", "Home", "End", "Backspace", "Delete")
    for shift in ("", "Shift+")
} | {"Ctrl+F", "Ctrl+H", "Ctrl+Space"}
_MENU_LETTERS = {f"Alt+{letter}" for letter in "FEVGBRDW"}  # Alt+F opens the File menu, and so on
_FUNCTION_KEYS = {f"F{n}" for n in range(1, 13)}


class BadKey(ValueError):
    """A key nobody can press, or one that must keep typing text."""


def normalized(text: str) -> str:
    """"ctrl+shift+s" as "Ctrl+Shift+S", "ctrl+k s" as "Ctrl+K S" (two keys, one after the other);
    "" (no key) stays "". Raises BadKey for anything PRISM would refuse, and for a key that types."""
    presses = re.sub(r"\s*\+\s*", "+", text).split()
    if len(presses) > 2:
        raise BadKey(f"{text.strip()} is more than two keys")
    return " ".join(_press(press, first=index == 0) for index, press in enumerate(presses))


def _press(text: str, first: bool) -> str:
    *modifiers, key = [part.strip() for part in text.split("+")]
    unknown = [part for part in modifiers if part.lower() not in _MODIFIERS]
    if unknown:
        raise BadKey(f"{unknown[0] or '+'} is not Ctrl, Alt or Shift")
    held = {_MODIFIERS[part.lower()] for part in modifiers}
    name = _key_name(key)
    if first and name not in _FUNCTION_KEYS and not held & {"Ctrl", "Alt"}:
        raise BadKey(f"{text} is needed for typing: add Ctrl or Alt")
    return "+".join([*(part for part in ("Ctrl", "Alt", "Shift") if part in held), name])


def _key_name(key: str) -> str:
    if len(key) == 1 and key.isascii() and key.isprintable() and not key.isspace():
        return key.upper()
    try:
        return _NAMED[key.lower()]
    except KeyError:
        raise BadKey(f"{key or 'nothing after +'} is not a key") from None


def check(text: str) -> str:
    """`normalized`, also refusing the keys the text editor keeps for editing."""
    key = normalized(text)
    first = first_of_two(key) or key
    if first in _EDITING:
        raise BadKey(f"{first} belongs to the text editor")
    if first in _MENU_LETTERS:
        raise BadKey(f"{first} opens a menu")
    return key


def first_of_two(key: str) -> str:
    """"Ctrl+K" of "Ctrl+K Ctrl+S"; "" for a single key."""
    first, _space, second = key.partition(" ")
    return first if second else ""


def _in_the_way(key: str, taken: Collection[str]) -> bool:
    """Whether one of `taken` is `key`, or the first key of the two while the other is that key alone."""
    return key in taken or first_of_two(key) in taken or any(first_of_two(other) == key for other in taken)


def layered(*layers: Mapping[str, str]) -> dict[str, str]:
    """Action -> key, the later layers winning; a layer's "" takes the action's key away."""
    keys: dict[str, str] = {}
    for layer in layers:
        taken = set(filter(None, layer.values()))
        keys = {action: key for action, key in keys.items() if action in layer or not _in_the_way(key, taken)}
        keys |= layer
    return {action: key for action, key in keys.items() if key}


def usable(layer: Mapping[str, str]) -> tuple[dict[str, str], list[str]]:
    """The layer's keys that can work, and why each other one is left out."""
    keys: dict[str, str] = {}
    problems = []
    for action, text in layer.items():
        try:
            key = check(text)
            if key and key in keys.values():
                raise BadKey(f"{key} is given twice")
            if key and _in_the_way(key, keys.values()):
                raise BadKey(f"{key}: another action has {first_of_two(key) or key} alone or as a first key")
            keys[action] = key
        except BadKey as error:
            problems.append(f"{action}: {error}")
    return keys, problems


def preset(name: str) -> dict[str, str]:
    """The keys of another editor, for the actions whose keys differ; "candide" is none."""
    if name == "candide":
        return {}
    return tomllib.loads((_FOLDER / f"{name}.toml").read_text(encoding="utf-8"))["keys"]
