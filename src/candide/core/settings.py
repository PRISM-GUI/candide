"""The user's settings, one TOML file, and what a project may set over them.

A project's file comes with the folder, so it only sets what cannot be turned against the user:
no key binding and no look. The few settings that the user sets for one project alone are kept
out of it, in the user's own folder: a project comes from elsewhere."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import threading
import tomllib
from collections.abc import Callable
from typing import Literal

import pydantic

from candide.core.files import read_regular, write_atomic
from candide.core.trust import user_settings, user_state

_LOGGER = logging.getLogger(__name__)
_MAX_BYTES = 256 * 1024
_PROJECT_MAY_SET = frozenset({"format_on_save", "languages"})
_FOR_ONE_PROJECT = frozenset({"build_jobs"})
_SAVING = threading.RLock()  # a command's thread may choose a language server while the window saves a key
_HEADER = "# Candide's settings. The Settings window rewrites this file: comments are not kept.\n"

Theme = Literal["dark", "light", "system", "classic_dark", "classic_light"]
Wrap = Literal["prose", "always", "never"]
SerialEnding = Literal["return", "newline", "both", "none"]
Keymap = Literal["candide", "vscode", "jetbrains"]
Tone = Literal["info", "warning", "error", "added", "modified", "deleted", "muted", "none"]


class Settings(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(frozen=True, strict=True)

    theme: Theme = "dark"
    zoom: int = pydantic.Field(100, ge=50, le=300)  # percent, of everything in the windows
    font: str = ""  # of code, by its family's name; "": Candide's own. Read when Candide opens
    format_on_save: bool = False
    organize_imports_on_save: bool = False
    tab_size: int = pydantic.Field(4, ge=1, le=16)  # columns, for a file that is not indented yet
    wrap: Wrap = "prose"  # the files whose long lines go on in the next row
    close_pairs: bool = True  # a bracket or a quote typed brings the one that closes it
    code_hints: bool = False  # types and names of arguments, from the language server, within the lines
    python_types: bool = False  # type errors of a Python project that has no type checker of its own
    spelling: bool = False  # misspelt words are underlined
    suggestions: bool = False  # what the server below would write next is greyed at the caret
    kept_headers: bool = True  # the first lines of the namespaces, the class, the function and the loops one reads stay at the top
    indent_guides: bool = True  # a thin line at each step of the indentation, in code
    spaces_shown: bool = False  # a dot for each space, an arrow for each tab
    wave_gap: int = pydantic.Field(2, ge=2, le=40)  # pixels between a wave and the next
    line_authors: bool = False  # who wrote each line, left of the line numbers
    review_talk_below: bool = False  # a review's conversation is under the changes, not beside them
    keymap: Keymap = "candide"
    build_jobs: int = pydantic.Field(0, ge=-1, le=1024)  # files compiled at the same time; 0: as many as the build tool chooses, -1: as the free memory holds
    shell: str = ""  # of the terminals, by its name or its path; "": the system's own
    serial_ending: SerialEnding = "return"  # what follows a line sent to a board
    neovim: bool = False  # the user's own Neovim edits the text
    web_pictures: bool = True  # of a Markdown page, in a trusted folder: whoever hosts them sees they are asked for
    # Desktop notifications, while another program is in front.
    notify_agents: bool = True
    notify_runs: bool = True
    notify_github: bool = True
    notify_monitor: bool = True
    # The background of each kind of message in an agent's chat; the agent's own words have none.
    chat_you_tone: Tone = "info"
    chat_candide_tone: Tone = "modified"
    chat_thinking_tone: Tone = "muted"
    # One program uses that much of the machine's memory, or keeps a core busy that long (0: never told).
    memory_alert_percent: int = pydantic.Field(50, ge=1, le=100)
    cpu_alert_minutes: int = pydantic.Field(30, ge=0)
    # Agents that agents start: at most that many at once, and that many levels below the agent the user started.
    agents_at_once: int = pydantic.Field(4, ge=1, le=16)
    agent_levels: int = pydantic.Field(2, ge=1, le=5)
    servers: dict[str, str] = {}  # a language's name -> its language server; without one, the first listed
    formatters: dict[str, str] = {}  # a language's name -> what formats it; without one, the first found
    languages: dict[str, Literal["primary"]] = {}  # settings or build files that count as code here; read when the folder opens
    suggestion_server: dict[str, str] = {}  # url, model, key_variable, certificate: see core/suggestions.py
    keys: dict[str, str] = {}  # a menu item's id or a command's name -> its key ("" for none)


class SettingsError(ValueError):
    """The settings file cannot be read, so it is not rewritten either."""


class SettingsStore:
    """`current` is the user's settings with the project's over them. Observers run on the thread
    that changed a setting."""

    def __init__(self, root: pathlib.Path, file: pathlib.Path | None = None, here: pathlib.Path | None = None):
        self.file = file or user_settings() / "settings.toml"
        self.here_file = here or _here_file(root)
        self._project_file = pathlib.Path(root) / ".candide" / "settings.toml"
        self._observers: list[Callable[[Settings], None]] = []
        self._bring_old_servers()
        self.current = self._read()

    def set(self, name: str, value) -> None:
        """Checks and saves one of the user's settings; pydantic.ValidationError refuses a wrong
        value, SettingsError a file that does not parse."""
        valid = Settings.model_validate({name: value}).model_dump()[name]
        self._change(lambda saved: {**saved, name: valid})

    def set_here(self, name: str, value) -> None:
        """Checks and saves one of the settings kept for this project alone; None takes it out."""
        if name not in _FOR_ONE_PROJECT:
            raise ValueError(f"{name} is not kept for one project")
        valid = None if value is None else Settings.model_validate({name: value}).model_dump()[name]
        self._change(lambda saved: _without(saved, name) if valid is None else {**saved, name: valid}, self.here_file)

    def here(self, name: str):
        """The value kept for this project, or None."""
        return _valid(_load_or_nothing(self.here_file, allow_symlink=True), self.here_file).get(name)

    def everywhere(self, name: str):
        """The user's value, for every project."""
        return _valid(_load_or_nothing(self.file, allow_symlink=True), self.file).get(name, getattr(Settings(), name))

    def set_entry(self, table: str, key: str, value: str) -> None:
        """One line of a table, such as the server of one language: the file's other lines are kept."""
        Settings.model_validate({table: {key: value}})
        self._change(lambda saved: {**saved, table: {**_table(saved, table), key: value}})

    def _change(self, changed: Callable[[dict], dict], file: pathlib.Path | None = None) -> None:
        with _SAVING:
            self._save(changed, file)
            self.current = self._read()
        self._tell()

    def read_again(self) -> None:
        """Another window, or the user in the file itself, may have changed them."""
        with _SAVING:
            before, self.current = self.current, self._read()
        if self.current != before:
            self._tell()

    def _tell(self) -> None:
        for observer in list(self._observers):
            observer(self.current)

    def observe(self, callback: Callable[[Settings], None]) -> Callable[[], None]:
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def _save(self, changed: Callable[[dict], dict], file: pathlib.Path | None = None) -> None:
        target = file or self.file
        with _SAVING:
            try:
                saved = _load(target, allow_symlink=True)
            except (OSError, ValueError) as error:
                raise SettingsError(f"{target} was not changed: {error}") from error
            target.parent.mkdir(parents=True, exist_ok=True)
            # through a link: a settings file kept in a dotfiles folder stays there
            write_atomic(target.resolve(), _HEADER + _toml(changed(saved)))

    @property
    def _old_servers_file(self) -> pathlib.Path:
        """Where the language servers' choice was kept until 2026-12."""
        return self.file.with_name("languages.toml")

    def _old_servers(self) -> dict[str, str]:
        if not self._old_servers_file.exists():
            return {}
        saved = _load_or_nothing(self._old_servers_file, allow_symlink=True)
        return {language: server for language, server in saved.items() if isinstance(server, str)}

    def _bring_old_servers(self) -> None:
        """The old file goes once its choices are in the settings; when they cannot be written, it is still read."""
        if not (old := self._old_servers()):
            return
        try:
            self._save(lambda saved: {**saved, "servers": {**old, **_table(saved, "servers")}})
            self._old_servers_file.unlink(missing_ok=True)
        except (OSError, SettingsError) as error:
            _LOGGER.warning("the language servers' choice stays in %s: %s", self._old_servers_file, error)

    def _read(self) -> Settings:
        old = self._old_servers()  # before the settings: another Candide may be moving it there
        user = _valid(_load_or_nothing(self.file, allow_symlink=True), self.file)
        user["servers"] = {**old, **user.get("servers", {})}
        here = _valid(_load_or_nothing(self.here_file, allow_symlink=True), self.here_file)
        project = _valid(_load_or_nothing(self._project_file, allow_symlink=False), self._project_file)
        allowed = {name: value for name, value in project.items() if name in _PROJECT_MAY_SET}
        if "languages" in allowed:
            allowed["languages"] = {**user.get("languages", {}), **allowed["languages"]}
        kept = {name: value for name, value in here.items() if name in _FOR_ONE_PROJECT}
        return Settings(**{**user, **kept, **allowed})


def user_only() -> SettingsStore:
    """The user's settings, for a window that shows no project."""
    return SettingsStore(user_settings())


def _here_file(root: pathlib.Path) -> pathlib.Path:
    """Where one project's own settings are kept, named after its folder: out of it, since a project
    comes from elsewhere."""
    digest = hashlib.sha256(os.fsencode(pathlib.Path(root).resolve())).hexdigest()[:16]
    return user_state() / "settings" / f"{digest}.toml"


def _load(file: pathlib.Path, allow_symlink: bool) -> dict:
    try:
        return tomllib.loads(read_regular(file, _MAX_BYTES, allow_symlink).decode("utf-8"))
    except FileNotFoundError:
        return {}
    except RecursionError as error:
        raise ValueError("it is nested too deeply") from error


def _load_or_nothing(file: pathlib.Path, allow_symlink: bool) -> dict:
    try:
        return _load(file, allow_symlink)
    except (OSError, ValueError) as error:
        _LOGGER.warning("ignoring %s: %s", file, error)
        return {}


def _table(saved: dict, name: str) -> dict:
    kept = saved.get(name)
    return kept if isinstance(kept, dict) else {}


def _without(saved: dict, name: str) -> dict:
    return {key: value for key, value in saved.items() if key != name}


def _valid(values: dict, file: pathlib.Path) -> dict:
    """The known settings with a right value: one mistake does not lose the others."""
    found = {}
    for name in values.keys() & Settings.model_fields.keys():
        try:
            found[name] = Settings.model_validate({name: values[name]}).model_dump()[name]
        except pydantic.ValidationError as error:
            _LOGGER.warning("%s: ignoring %s: %s", file, name, error.errors()[0]["msg"])
    return found


def _toml(values: dict) -> str:
    """Plain values first, then one table per dict, as TOML wants them. What a newer Candide
    saved is kept as long as it has these shapes."""
    plain = {name: value for name, value in values.items() if not isinstance(value, dict)}
    tables = {name: value for name, value in values.items() if isinstance(value, dict)}
    lines = [_line(name, value) for name, value in plain.items()]
    for name, table in tables.items():
        lines += ["", f"[{json.dumps(name)}]", *(_line(key, value) for key, value in table.items())]
    return "\n".join(lines) + "\n"


def _line(name: str, value) -> str:
    return f"{json.dumps(name)} = {_value(value)}"


def _value(value) -> str:
    """JSON's strings, numbers, booleans and lists of them are TOML too; a nested table or a
    date is not one of Candide's settings."""
    if isinstance(value, dict):
        return "{" + ", ".join(_line(key, item) for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_value(item) for item in value) + "]"
    if isinstance(value, (str, bool, int, float)):
        return json.dumps(value)
    return str(value)  # a date or a time, written as TOML does
