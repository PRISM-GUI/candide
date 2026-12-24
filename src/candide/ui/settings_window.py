"""The Settings window: the look, format on save, the preset the keys start from, and a table of
every action with its key, edited in place. A change is saved at once."""

from __future__ import annotations

import typing
from collections.abc import Callable
from typing import NamedTuple

import prism

from candide.core.keys import BadKey, check, layered, preset, usable
from candide.core.settings import Keymap, Settings, SettingsError, Theme
from candide.ui import menus
from candide.ui.palette import runnable

THEMES = {"dark": "Dark", "light": "Light", "system": "As the system",
          "classic_dark": "Classic dark", "classic_light": "Classic light"}
KEYMAPS = {"candide": "Candide", "vscode": "VS Code", "jetbrains": "JetBrains"}
assert set(THEMES) == set(typing.get_args(Theme)) and set(KEYMAPS) == set(typing.get_args(Keymap))
DEFAULT = "default"
_NOTIFY = ("notify_agents", "notify_runs", "notify_github", "notify_monitor")
KEYS_HINT = (
    f'Double-click a key to change it. Two keys in a row: "{prism.shortcut_text("Ctrl+K Ctrl+S")}". Empty: no key. "{DEFAULT}": the original one.'
)
_COLUMNS = ("Action", "Key", "Set by", "Name")
_KEY = _COLUMNS.index("Key")


def keys_of(settings: Settings) -> tuple[dict[str, str], list[str]]:
    """Action -> key with these settings, and what is wrong with the user's own."""
    own, problems = usable(settings.keys)
    return layered(menus.default_keys(), preset(settings.keymap), own), problems


class _Row(NamedTuple):
    action: str
    key: str
    source: str
    name: str


def key_rows(settings: Settings, commands: list[str]) -> list[_Row]:
    """Each menu item, then each command no menu has."""
    keys, _problems = keys_of(settings)
    own, _problems = usable(settings.keys)
    theirs = preset(settings.keymap)

    def row(action: str, name: str) -> _Row:
        source = "you" if name in own else KEYMAPS[settings.keymap] if name in theirs else ""
        return _Row(action, prism.shortcut_text(keys.get(name, "")), source, name)

    listed = [row(item.text.replace("&", "").rstrip("\u2026"), item.id) for item in menus.items()]
    shown = {item.name for item in listed}
    return listed + [row(name, name) for name in sorted(commands) if name not in shown]


class KeysTable:
    """A PRISM TableSource; an edited key goes to `change(name, text)`, which says if it was taken."""

    def __init__(self) -> None:
        self.change: Callable[[str, str], bool] = lambda _name, _text: False
        self._rows: list[_Row] = []

    def show(self, rows: list[_Row]) -> None:
        self._rows = rows

    def column_count(self) -> int:
        return len(_COLUMNS)

    def row_count(self) -> int:
        return len(self._rows)

    def header(self, col: int) -> str:
        return _COLUMNS[col]

    def cell_text(self, row: int, col: int) -> str:
        return self._rows[row][col]

    def editable(self, col: int) -> bool:
        return col == _KEY

    def set_cell(self, row: int, col: int, text: str) -> bool:
        return col == _KEY and self.change(self._rows[row].name, text)


class SettingsSide:
    """Held by the window, `w`: its st_* fields."""

    def __init__(self, window):
        self.w = window
        self._store = window.core.settings
        window.st_keys_source.change = self._change_key
        window.st_theme.observe(lambda label: self._chosen("theme", THEMES, label))
        window.st_keymap.observe(lambda label: self._chosen("keymap", KEYMAPS, label))
        window.st_format.observe(lambda on: self._set("format_on_save", bool(on)))
        window.st_web_pictures.observe(lambda on: self._set("web_pictures", bool(on)))
        for name in _NOTIFY:
            getattr(window, f"st_{name}").observe(lambda on, name=name: self._set(name, bool(on)))
        window.st_close.observe(lambda _clicks: setattr(window.st_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.st_title),
                vb.hstack(w.st_theme_label, w.st_theme, w.st_keymap_label, w.st_keymap),
                vb.hstack(w.st_format, w.st_web_pictures),
                vb.widget(w.st_notify_label),
                vb.hstack(*(getattr(w, f"st_{name}") for name in _NOTIFY)),
                vb.table(w.st_keys, filter=True),
                vb.widget(w.st_note),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.st_close))),
            )
        )

    def show(self) -> None:
        settings = self._store.current
        self.w.st_theme.value = THEMES[settings.theme]
        self.w.st_keymap.value = KEYMAPS[settings.keymap]
        self.w.st_format.value = settings.format_on_save
        self.w.st_web_pictures.value = settings.web_pictures
        for name in _NOTIFY:
            getattr(self.w, f"st_{name}").value = getattr(settings, name)
        _keys, problems = keys_of(settings)
        self.w.st_note.value = "\n".join([*problems, KEYS_HINT])
        self._refresh_keys()
        self.w.st_popup.open = True

    def _refresh_keys(self) -> None:
        commands = [info.name for info in runnable(self.w.core.commands.list())]
        self.w.st_keys_source.show(key_rows(self._store.current, commands))
        self.w.st_keys.refresh()

    def _chosen(self, name: str, labels: dict[str, str], label: str | None) -> None:
        value = next((value for value, text in labels.items() if text == label), None)
        if value is not None:
            self._set(name, value)

    def _set(self, name: str, value) -> bool:
        if getattr(self._store.current, name) == value:
            return True
        try:
            self._store.set(name, value)
        except (OSError, SettingsError) as error:
            self.w.st_note.value = f"Not saved: {error}"
            return False
        self.w.st_note.value = KEYS_HINT
        self._refresh_keys()
        return True

    def _change_key(self, name: str, text: str) -> bool:
        others = {action: key for action, key in self._store.current.keys.items() if action != name}
        if text.strip().lower() == DEFAULT:
            return self._set("keys", others)
        try:
            key = check(text)
        except BadKey as error:
            self.w.st_note.value = str(error)
            return False
        # The key moves here from another action the user gave it to.
        kept = {action: other for action, other in others.items() if not key or other != key}
        return self._set("keys", {**kept, name: key})


def apply_theme(settings: Settings, compact: bool = True) -> None:
    """While the app runs. `compact`: the tight margins of a window made of panels."""
    prism.set_theme(settings.theme, compact=compact)
