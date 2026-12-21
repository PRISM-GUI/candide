"""Which key does what: Candide's own keys, a preset's over them, then the user's.

An action is a menu item's id or a command's name. When a layer gives a key to an action, the
action a layer below gave it to loses it: a key never means two things."""

from __future__ import annotations

import pathlib
import tomllib
from collections.abc import Mapping

_FOLDER = pathlib.Path(__file__).resolve().parent.parent / "keymaps"
_MODIFIERS = {"ctrl": "Ctrl", "cmd": "Ctrl", "alt": "Alt", "shift": "Shift"}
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
_MENU_LETTERS = {f"Alt+{letter}" for letter in "FEGBRDV"}  # Alt+F opens the File menu, and so on
_FUNCTION_KEYS = {f"F{n}" for n in range(1, 13)}


class BadKey(ValueError):
    """A key nobody can press, or one that must keep typing text."""


def normalized(text: str) -> str:
    """"ctrl+shift+s" as "Ctrl+Shift+S"; "" (no key) stays "". Raises BadKey for anything PRISM
    would refuse, and for a key that types."""
    text = text.strip()
    if not text:
        return ""
    *modifiers, key = [part.strip() for part in text.split("+")]
    unknown = [part for part in modifiers if part.lower() not in _MODIFIERS]
    if unknown:
        raise BadKey(f"{unknown[0] or '+'} is not Ctrl, Alt or Shift")
    held = {_MODIFIERS[part.lower()] for part in modifiers}
    name = _key_name(key)
    if name not in _FUNCTION_KEYS and not held & {"Ctrl", "Alt"}:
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
    if key in _EDITING:
        raise BadKey(f"{key} belongs to the text editor")
    if key in _MENU_LETTERS:
        raise BadKey(f"{key} opens a menu")
    return key


def layered(*layers: Mapping[str, str]) -> dict[str, str]:
    """Action -> key, the later layers winning; a layer's "" takes the action's key away."""
    keys: dict[str, str] = {}
    for layer in layers:
        taken = set(filter(None, layer.values()))
        keys = {action: key for action, key in keys.items() if key not in taken or action in layer}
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
            keys[action] = key
        except BadKey as error:
            problems.append(f"{action}: {error}")
    return keys, problems


def preset(name: str) -> dict[str, str]:
    """The keys of another editor, for the actions whose keys differ; "candide" is none."""
    if name == "candide":
        return {}
    return tomllib.loads((_FOLDER / f"{name}.toml").read_text(encoding="utf-8"))["keys"]
