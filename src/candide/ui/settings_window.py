"""The Settings window: the look, what serves and formats each language, the preset the keys start from, and a table of
every action with its key, edited in place. A change is saved at once."""

from __future__ import annotations

import functools
import threading
import typing
from collections.abc import Callable
from typing import NamedTuple

import prism

from candide.core import server_choice, shells
from candide.core.build_limit import BY_MEMORY
from candide.core.keys import BadKey, check, layered, preset, usable
from candide.core.languages import Language
from candide.core.settings import Keymap, Settings, SettingsError, Theme, Tone, Wrap
from candide.ui import menus
from candide.ui.palette import runnable
from candide.ui.suggestions_side import SuggestionsPage

THEMES = {"dark": "Dark", "light": "Light", "system": "As the system",
          "classic_dark": "Classic dark", "classic_light": "Classic light"}
KEYMAPS = {"candide": "Candide", "vscode": "VS Code", "jetbrains": "JetBrains"}
WRAPS = {"prose": "In text and Markdown", "always": "In every file", "never": "Never"}
assert set(WRAPS) == set(typing.get_args(Wrap))
TONES = {"info": "Information", "warning": "Warning", "error": "Error", "added": "Added", "modified": "Changed",
         "deleted": "Removed", "muted": "Muted", "none": "None"}
assert set(TONES) == set(typing.get_args(Tone))
# The background of each kind of message in an agent's chat, and the words before its choice.
_TONED = {"chat_you_tone": "Your messages to agents", "chat_candide_tone": "Candide's messages to agents",
          "chat_thinking_tone": "What agents thought"}
assert set(THEMES) == set(typing.get_args(Theme)) and set(KEYMAPS) == set(typing.get_args(Keymap))
OWN_FONT = "Candide's own"
OWN_SHELL = "The system's own"
AS_EVERYWHERE = "As everywhere"  # a number that this project does not set for itself
ZOOMS = (50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300)  # percent
# A number's choices: what each value is called.
_NUMBERS = {
    "tab_size": {2: "2", 3: "3", 4: "4", 8: "8"},
    "build_jobs": {0: "As many as the machine can", BY_MEMORY: "As the free memory allows", **{each: f"{each} at most" for each in (1, 2, 3, 4, 6, 8, 12, 16)}},
    "memory_alert_percent": {each: f"{each}% of the memory" for each in (25, 50, 75, 90)},
    "cpu_alert_minutes": {0: "Never", **{each: f"{each} minutes" for each in (5, 10, 30, 60, 120)}},
    "agents_at_once": {each: f"{each} at most" for each in (1, 2, 4, 6, 8, 12, 16)},
    "agent_levels": {1: "Workers only", **{each: f"{each} levels" for each in (2, 3, 4, 5)}},
}
_HERE = ("build_jobs",)  # the numbers that this project may also set for itself
DEFAULT = "default"
_PAGES = ("General", "Languages", "Suggestions", "Keys")
_NOTIFY = ("notify_agents", "notify_runs", "notify_github", "notify_monitor")
# Each setting a box says yes or no to, and the box that says it.
_BOOLEAN_FIELDS = {
    "format_on_save": "st_format", "organize_imports_on_save": "st_organize_imports", "close_pairs": "st_close_pairs",
    "code_hints": "st_code_hints", "python_types": "st_python_types", "spelling": "st_spelling", "kept_headers": "st_kept_headers",
    "indent_guides": "st_indent_guides", "neovim": "st_neovim", "web_pictures": "st_web_pictures",
    **{name: f"st_{name}" for name in _NOTIFY},
}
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


def _named_by(rows: list[_Row], key: str, other_than: str) -> str:
    return next((f"\u201c{row.action}\u201d" for row in rows if key and row.key == key and row.name != other_than), "")


def _number_label(name: str, value: int) -> str:
    """A number written in the file by hand is a choice too."""
    return _NUMBERS[name].get(value, str(value))


class KeysTable:
    """A PRISM TableSource; an edited key goes to `change(name, text)`, which says if it was taken."""

    def __init__(self) -> None:
        self.change: Callable[[str, str], bool] = lambda _name, _text: False
        self._rows: list[_Row] = []

    def show(self, rows: list[_Row]) -> None:
        self._rows = rows

    def rows(self) -> list[_Row]:
        return self._rows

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


class LanguagesPage:
    """What serves and what formats a language, one at a time: the open file's first. Held by the window, `w`."""

    def __init__(self, window, note: Callable[[str], None]):
        self.w = window
        self._note = note
        self._languages = {language.display_name: language for language in window.core.languages.all() if language.servers or language.formatters}
        self._names: dict[str, str] = {}  # what a choice says -> the program's name
        self._filling = False  # the page itself changes a field: no choice of the user's
        self._server = self._choice("st_server", self._server_chosen)
        self._formatter = self._choice("st_formatter", self._formatter_chosen)
        window.st_language.options = sorted(self._languages, key=str.casefold)
        window.st_language.observe(lambda name: name and self.show())

    def _choice(self, name: str, chosen):
        field = getattr(self.w, name)

        def changed(label: str | None) -> None:
            if label and not self._filling:
                chosen(self._shown(), self._names[label])

        field.observe(changed)
        return field

    def _shown(self) -> Language:
        return self._languages[self.w.st_language.value]

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(lambda: (vb.form(lambda: self._rows(vb)), vb.widget(w.st_format), vb.widget(w.st_organize_imports)))

    def _rows(self, vb) -> None:
        vb.form_row("Language", self.w.st_language)
        vb.form_row("Language server", self._server)
        vb.form_row("Formatted by", self._formatter)

    def show_for(self, path: str | None) -> None:
        """The language of the file at `path`, else the one shown last."""
        language = self.w.core.languages.for_path(path) if path else None
        shown = language.display_name if language is not None else self.w.st_language.value
        self.w.st_language.value = shown if shown in self._languages else next(iter(self.w.st_language.options))
        self.show()

    def show(self) -> None:
        language = self._shown()
        self._offer("st_server", language.servers, server_choice.chosen(language) if language.servers else None)
        self._offer("st_formatter", server_choice.formatters(language), server_choice.formatter(language))

    def _offer(self, name: str, programs: list, current) -> None:
        field = getattr(self.w, name)
        labels = {program.name: server_choice.describe(program, current=False) for program in programs}
        self._names |= {label: name for name, label in labels.items()}
        self._filling = True
        try:
            field.options = list(labels.values())  # says the value again when the new ones have it too
            if current is not None:
                field.value = labels[current.name]
        finally:
            self._filling = False

    def _server_chosen(self, language: Language, name: str) -> None:
        if name != server_choice.chosen(language).name:
            self._wait(self.w._pick_server(language.name, name))

    def _formatter_chosen(self, language: Language, name: str) -> None:
        if name != server_choice.formatter(language).name:
            self._wait(self.w._run_command(
                "language.choose_formatter", worker=self.w._installer, language=language.name, formatter=name
            ))

    def _wait(self, future) -> None:
        """It may be installed first, or refused: the page then says what is used."""
        if future is not None:
            self._note("One moment\u2026")
            future.add_done_callback(lambda done: self.w._post(lambda: self._done(done)))

    def _done(self, future) -> None:
        if future.cancelled():
            return
        self._note(str(future.exception() or ""))
        self.show()


class SettingsSide:
    """Held by the window, `w`: its st_* fields."""

    def __init__(self, window):
        self.w = window
        self._store = window.core.settings
        self._filling = False  # the page itself changes a field: no choice of the user's
        window.st_keys_source.change = self._change_key
        window.st_theme.observe(lambda label: self._chosen("theme", THEMES, label))
        window.st_keymap.observe(lambda label: self._chosen("keymap", KEYMAPS, label))
        window.st_wrap.observe(lambda label: self._chosen("wrap", WRAPS, label))
        for name in _TONED:
            getattr(window, f"st_{name}").observe(functools.partial(self._chosen, name, TONES))
        window.st_zoom.observe(lambda label: label and self._set("zoom", int(label.rstrip("%"))))
        window.st_font.observe(lambda label: self._listed_chosen("font", OWN_FONT, label))
        window.st_shell.observe(lambda label: self._listed_chosen("shell", OWN_SHELL, label))
        for name in _NUMBERS:
            getattr(window, f"st_{name}").observe(functools.partial(self._number_chosen, name))
        for name in _HERE:
            getattr(window, f"st_{name}_here").observe(functools.partial(self._number_chosen, name, here=True))
        for name, field in _BOOLEAN_FIELDS.items():
            getattr(window, field).observe(functools.partial(self._boolean_chosen, name))
        self._languages = LanguagesPage(window, lambda text: setattr(window.st_note, "value", text))
        self._suggestions = SuggestionsPage(window, self._set)
        window.st_close.observe(lambda _clicks: setattr(window.st_popup, "open", False))

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.st_title),
                vb.tabs(w.st_page, list(zip(_PAGES, (self._build_general, self._languages.build, self._suggestions.build, self._build_keys)))),
                vb.hstack(lambda: (vb.widget(w.st_note), vb.spacer(), vb.widget(w.st_close))),
            )
        )

    def _build_general(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(lambda: (
                    vb.form_row("Theme", w.st_theme),
                    vb.form_row("Zoom", w.st_zoom),
                    vb.form_row("Font of code", w.st_font),
                    vb.form_row("Wrap long lines", w.st_wrap),
                    vb.form_row("Indent new files by", w.st_tab_size),
                    vb.form_row("Files compiled at once", w.st_build_jobs),
                    vb.form_row("The same, in this project", w.st_build_jobs_here),
                    prism.has_terminal and vb.form_row("Shell of terminals", w.st_shell),
                    vb.form_row("Say when a program uses", w.st_memory_alert_percent),
                    vb.form_row("or keeps a core busy for", w.st_cpu_alert_minutes),
                    *(vb.form_row(words, getattr(w, f"st_{name}")) for name, words in _TONED.items()),
                    vb.form_row("Agents started by agents", w.st_agents_at_once),
                    vb.form_row("Sub-agents go down", w.st_agent_levels),
                )),
                vb.widget(w.st_close_pairs),
                vb.widget(w.st_code_hints),
                vb.widget(w.st_kept_headers),
                vb.widget(w.st_indent_guides),
                vb.widget(w.st_python_types),
                vb.widget(w.st_spelling),
                vb.widget(w.st_web_pictures),
                vb.widget(w.st_notify_label),
                vb.hstack(*(getattr(w, f"st_{name}") for name in _NOTIFY)),
            )
        )

    def _build_keys(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(lambda: vb.form_row("Keys of", w.st_keymap)),
                vb.widget(w.st_neovim),
                vb.table(w.st_keys, filter=True),
                vb.widget(w.st_keys_hint),
            )
        )

    def show(self) -> None:
        self._store.read_again()
        settings = self._store.current
        self.w.st_theme.value = THEMES[settings.theme]
        self.w.st_keymap.value = KEYMAPS[settings.keymap]
        self.w.st_wrap.value = WRAPS[settings.wrap]
        for name in _TONED:
            getattr(self.w, f"st_{name}").value = TONES[getattr(settings, name)]
        self._show_zoom(settings.zoom)
        self._show_listed("font", OWN_FONT, [])
        self._show_listed("shell", OWN_SHELL, [])
        threading.Thread(target=self._look_for_choices, name="candide-choices", daemon=True).start()
        for name in _NUMBERS:
            self._show_number(name, self._store.everywhere(name) if name in _HERE else getattr(settings, name))
        for name in _HERE:
            self._show_number_here(name)
        self._suggestions.show(settings)
        self._languages.show_for(self.w.current_path)
        for name, field in _BOOLEAN_FIELDS.items():
            getattr(self.w, field).value = getattr(settings, name)
        _keys, problems = keys_of(settings)
        self.w.st_note.value = "\n".join(problems)
        self._refresh_keys()
        self.w.st_popup.open = True

    def show_suggestions(self) -> None:
        self.show()
        self.w.st_page.value = _PAGES.index("Suggestions")

    def _look_for_choices(self) -> None:
        """On a thread: a machine may have thousands of fonts."""
        there = shells.installed(self.w.core.workspace.root)
        self.w._post(lambda: self._show_listed("shell", OWN_SHELL, there))
        families = list(prism.mono_fonts())
        self.w._post(lambda: self._show_listed("font", OWN_FONT, families))

    def _show_listed(self, name: str, own: str, found: list[str]) -> None:
        """The one chosen is listed even when this machine does not have it."""
        chosen, field = getattr(self._store.current, name), getattr(self.w, f"st_{name}")
        field.options = [own, *sorted({*found, *([chosen] if chosen else [])}, key=str.casefold)]
        field.value = chosen or own

    def _listed_chosen(self, name: str, own: str, label: str | None) -> None:
        if label is not None:
            self._set(name, "" if label == own else label)

    def _show_number(self, name: str, value: int) -> None:
        """One written in the file by hand is a choice too."""
        options = [_number_label(name, each) for each in sorted({*_NUMBERS[name], value})]
        self._show_choice(getattr(self.w, f"st_{name}"), options, _number_label(name, value))

    def _show_number_here(self, name: str) -> None:
        """What this project keeps of its own, else "As everywhere" with what that is."""
        kept, everywhere = self._store.here(name), self._store.everywhere(name)
        values = {*_NUMBERS[name], everywhere, *([] if kept is None else [kept])}
        options = [AS_EVERYWHERE, *(_number_label(name, each) for each in sorted(values))]
        shown = AS_EVERYWHERE if kept is None else _number_label(name, kept)
        self._show_choice(getattr(self.w, f"st_{name}_here"), options, shown)

    def _show_choice(self, field, options: list[str], value: str) -> None:
        """Says what the settings are; the page's own change is nobody's choice."""
        self._filling = True
        try:
            field.options = options
            field.value = value
        finally:
            self._filling = False

    def _number_chosen(self, name: str, label: str | None, here: bool = False) -> None:
        """`here`: what this project keeps of its own, "As everywhere" going back to the user's."""
        if not label or self._filling:
            return
        if here and label == AS_EVERYWHERE:
            self._set_here(name, None)
            return
        named = {text: value for value, text in _NUMBERS[name].items()}
        value = named[label] if label in named else int(label)
        if here:
            self._set_here(name, value)
        else:
            self._set(name, value)

    def _show_zoom(self, zoom: int) -> None:
        self.w.st_zoom.options = [f"{each}%" for each in sorted({*ZOOMS, zoom})]
        self.w.st_zoom.value = f"{zoom}%"

    def zoom(self, steps: int) -> None:
        """Larger by a step, or smaller; 0 for the usual size."""
        zoom = zoomed(self._store.current.zoom, steps) if steps else 100
        if self._set("zoom", zoom):
            self._show_zoom(zoom)
            self.w.status.value = f"Zoom: {zoom}%"

    def _refresh_keys(self) -> None:
        commands = [info.name for info in runnable(self.w.core.commands.list())]
        self.w.st_keys_source.show(key_rows(self._store.current, commands))
        self.w.st_keys.refresh()

    def _chosen(self, name: str, labels: dict[str, str], label: str | None) -> None:
        value = next((value for value, text in labels.items() if text == label), None)
        if value is not None:
            self._set(name, value)

    def _boolean_chosen(self, name: str, on: bool) -> None:
        """A box that could not be kept shows what the settings hold instead."""
        if not self._set(name, bool(on)):
            getattr(self.w, _BOOLEAN_FIELDS[name]).value = getattr(self._store.current, name)

    def _set(self, name: str, value) -> bool:
        if (self._store.everywhere(name) if name in _HERE else getattr(self._store.current, name)) == value:
            return True
        if not self._saved(lambda: self._store.set(name, value)):
            return False
        self._refresh_keys()
        return True

    def _set_here(self, name: str, value) -> bool:
        """One this project keeps alone; None gives it back to the user's."""
        if self._store.here(name) == value:
            return True
        return self._saved(lambda: self._store.set_here(name, value))

    def _saved(self, change: Callable[[], None]) -> bool:
        """The note says why when a choice cannot be kept."""
        try:
            change()
        except (OSError, SettingsError) as error:
            self.w.st_note.value = f"Not saved: {error}"
            return False
        self.w.st_note.value = ""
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
        had = _named_by(self.w.st_keys_source.rows(), prism.shortcut_text(key), name)
        done = self._set("keys", {**kept, name: key})
        if done and had:
            self.w.st_note.value = f"{prism.shortcut_text(key)} was the key of {had}, which has none now"
        return done


def apply_look(settings: Settings, compact: bool = True) -> None:
    """While the app runs. `compact`: the tight margins of a window made of panels."""
    prism.set_theme(settings.theme, compact=compact)
    prism.set_zoom(settings.zoom / 100)


def is_light(settings: Settings) -> bool:
    """Whether pictures are for a light window. UI thread."""
    return prism.theme() == "light" if settings.theme == "system" else settings.theme in ("light", "classic_light")


def zoomed(now: int, steps: int) -> int:
    """The next larger zoom, or the next smaller one when `steps` is negative."""
    if steps > 0:
        return min((zoom for zoom in ZOOMS if zoom > now), default=ZOOMS[-1])
    return max((zoom for zoom in ZOOMS if zoom < now), default=ZOOMS[0])
