"""The Terminal panel: shells in the project's folder, one per tab. Nothing but the user types in them:
no command sends text to a shell, so no agent can."""

from __future__ import annotations

import functools
import os
import pathlib
import time
from collections.abc import Callable, Collection, Mapping

import prism

from candide.core import shells
from candide.core.panels import is_shown
from candide.core.trust import Trust
from candide.core.python_choice import folder_of, is_conda, is_environment
from candide.core.workspace import is_network_path, project_python
from candide.plugins.compiler_output import resolve, shown
from candide.plugins.run import python_env
from candide.ui import hints, panel_icons
from candide.ui.console_links import file_url_target, find_links

PANEL = "terminal"
RENAME, RESTART = "Rename…", "Restart"
NOT_HERE = "This build of PRISM has no terminal"
_APP_KEYS = ("window.command_palette", "window.terminal", "window.new_terminal")
_RESET = b"\x1bc"  # the escape code that empties a terminal and undoes every mode a program set
# A shell gone this soon could not start: its tab stays, to show what it said.
_STARTED_SECONDS = 2.0
_PASTE_START, _PASTE_END, _PASTE_WIDTH = 8, 4, 200  # what the question shows of a long paste


def free_name(base: str, taken: Collection[str]) -> str:
    names = [base, *(f"{base} {number}" for number in range(2, len(taken) + 3))]
    return next(name for name in names if name not in taken)


def project_environment(python: pathlib.Path, inherited: Mapping[str, str]) -> dict[str, str]:
    """What activating `python`'s environment sets; nothing when it is in none."""
    folder = folder_of(python)
    if not is_environment(folder):
        return {}
    path = os.pathsep.join([str(python.parent), *filter(None, [inherited.get("PATH")])])
    return {"CONDA_PREFIX" if is_conda(folder) else "VIRTUAL_ENV": str(folder), "PATH": path}


def paste_preview(text: str) -> str:
    """The lines a paste would run, control characters made visible; says what it leaves out."""
    lines = ["".join(c if c.isprintable() else ascii(c)[1:-1] for c in line) for line in text.splitlines()]
    lines = [line if len(line) <= _PASTE_WIDTH else f"{line[:_PASTE_WIDTH]}\u2026 ({len(line)} characters)" for line in lines]
    hidden = len(lines) - _PASTE_START - _PASTE_END
    if hidden > 0:
        lines[_PASTE_START:-_PASTE_END] = [f"\u2026 {hidden} lines not shown \u2026"]
    return "\n".join(lines)


class _Shell:
    def __init__(self, term):
        self.term = term
        self.name = ""
        self.started = 0.0
        self.program: list[str] = []  # what it runs; none for the user's shell
        self.place: tuple[str, dict[str, str]] | None = None  # the folder and the variables of a program of the project
        self.told: Callable[[int | None], None] | None = None  # its code once it ended, None when it was ended or replaced

    def tell(self, code: int | None) -> None:
        told, self.told = self.told, None
        if told is not None:
            told(code)

    @property
    def busy(self) -> bool:
        """Closing it would end something: not so for a program that only shows what runs elsewhere."""
        return self.term.running if self.place is not None else self.term.busy and not self.program


class TerminalSide:
    """Held by the window, `w`: its tm_* fields."""

    def __init__(self, window):
        self.w = window
        self._shells: dict[str, _Shell] = {}  # by tab
        self._order: list[str] = []
        self._spare: list[_Shell] = []  # closed ones, used again: a window keeps every terminal it made
        self._quiet = False
        self._confirmed = self._refused = None  # what the open question's yes does, and its no
        self._hint = hints.Hint(hints.TERMINAL)
        self._focus_built = False
        if not prism.has_terminal:
            return
        window.tm_tabs.observe_remove(lambda _index: self._tabs_changed())
        window.tm_name.on_submit(self.renamed)
        for button, act in (
            (window.tm_new, self.new),
            (window.tm_yes, lambda: self.answered(True)),
            (window.tm_no, lambda: self.answered(False)),
        ):
            button.observe(lambda _clicks, act=act: act())
        window.tm_more.on_choice(lambda item: {RENAME: self._ask_name, RESTART: self.restart}[item]())
        window.layout.observe_shown(lambda names: PANEL in names and self._first_seen())
        window.core.panels.add(PANEL, "Terminal", self._build_panel, area="bottom", icon=panel_icons.TERMINAL)

    @property
    def busy(self) -> bool:
        return bool(self.busy_names())

    def busy_names(self) -> list[str]:
        return [name for name, shell in self._shells.items() if shell.busy]

    def in_front(self):
        """The terminal of the shown tab, or None."""
        shell = self._current()
        return None if shell is None else shell.term

    def terminal(self, name: str):
        return self._shells[name].term

    def close(self) -> None:
        for shell in self._shells.values():
            shell.tell(None)
            shell.term.stop()

    def start(self) -> None:
        """The project was closed with the panel in sight: a shell is in it again; the keyboard stays where it is.
        Not in a folder of strangers, which can hold a layout of its own."""
        if prism.has_terminal and not self._shells and self._in_sight() and Trust().trusts(self.w.core.workspace.root):
            self._quiet = True
            try:
                self.new()
            finally:
                self._quiet = False

    def _first_seen(self) -> None:
        """Its tab was clicked: who opens a terminal wants a shell in it, and the keyboard there."""
        empty = not self._shells
        self.start()
        self._focus_built = empty and self.w.layout.auto_open == PANEL

    def _in_sight(self) -> bool:
        layout = self.w.layout
        return layout.auto_open == PANEL or (PANEL not in layout.closed and is_shown(layout.value, PANEL))

    def toggle(self) -> None:
        """Hides the panel when it shows a shell; else shows it, with one in it."""
        w = self.w
        if not prism.has_terminal:
            w.status.value = NOT_HERE
        elif not self._shells:
            self.new()
        elif w.layout.auto_open == PANEL:
            w.layout.auto_open = ""
        elif self._in_sight():
            w.layout.closed = [*w.layout.closed, PANEL]
        else:
            self._show()

    def new(self) -> None:
        self._open(shells.name_of(self._own_shell()[0]), [])

    def _own_shell(self) -> list[str]:
        return shells.command(self.w.core.settings.current.shell, self.w.core.workspace.root)

    def type(self, command: str):
        """Puts `command` on the line of a new shell; the user reads it, and runs it. Returns the terminal, if any."""
        self.new()
        if (term := self.in_front()) is not None:
            term.paste(command)
        return term

    def runs_a_command(self, term) -> bool | None:
        """None once it is closed."""
        return next((term.busy for shell in self._shells.values() if shell.term is term), None)

    def open_program(self, name: str, argv: list[str]) -> None:
        """A tab that runs `argv`, or the one that does already."""
        for shell in self._shells.values():
            if shell.program == argv:
                self._select(shell.name)
                self._show()
                return
        self._open(name, argv)

    def run(
        self, name: str, argv: list[str], cwd: pathlib.Path, env: dict[str, str], told: Callable[[int | None], None] | None = None
    ) -> Callable[[], None]:
        """A program of the project, in the tab where it ran before: started again there. The tab stays when it ends. Gives
        what stops it; `told`: its code then, None when it was ended here or something else took its place."""
        place = (str(cwd), env)
        for shell in self._shells.values():
            if shell.place is not None and shell.name == name:
                self._select(name)
                self._show()
                self._run_in(shell, argv, place, told)
                return shell.term.stop
        shell = self._open(name, argv, place, told)
        return shell.term.stop if shell is not None else lambda: None

    def _run_in(self, shell: _Shell, argv: list[str], place: tuple[str, dict[str, str]], told) -> None:
        def start() -> None:
            shell.program, shell.place = argv, place
            self._start(shell, told)

        if shell.busy:
            self.ask(f"A program is still running in \u201c{shell.name}\u201d. End it?", start, lambda: told and told(None))
        else:
            start()

    def _open(self, name: str, argv: list[str], place: tuple[str, dict[str, str]] | None = None, told=None) -> _Shell | None:
        w = self.w
        if not prism.has_terminal:
            w.status.value = NOT_HERE
            told and told(None)
            return None
        shell = self._ready()
        shell.name, shell.program, shell.place = free_name(name, self._shells), argv, place
        self._connect(shell)
        self._shells[shell.name] = shell
        self._start(shell, told)
        w.tm_tabs.push(shell.name)
        self._hint.show(False)
        self._order = w.tm_tabs.to_list()
        self._select(shell.name)
        self._show()
        return shell

    def _ready(self) -> _Shell:
        """A closed one if there is one."""
        return self._spare.pop() if self._spare else _Shell(self.w.new_terminal(app_keys=self._app_keys()))

    def restart(self) -> None:
        shell = self._current()
        if shell is None:
            self.new()
        elif shell.busy:
            self.ask(f"A program is still running in \u201c{shell.name}\u201d. End it?", lambda: self._start(shell))
        else:
            self._start(shell)

    def renamed(self, text: str) -> None:
        w, shell, name = self.w, self._current(), text.strip()
        w.tm_name_popup.open = False
        if shell is None or not name or name == shell.name:
            return
        if name in self._shells:
            w.status.value = f"There is already a terminal named {name}"
            return
        names = w.tm_tabs.to_list()
        index = names.index(shell.name)
        del self._shells[shell.name]
        self._shells[name] = shell
        shell.name = names[index] = name
        self._order = names
        w.tm_tabs.set(index, name)
        self._select(name)

    def answered(self, yes: bool) -> None:
        act, refused, self._confirmed, self._refused = self._confirmed, self._refused, None, None
        self.w.tm_confirm.open = False
        if (chosen := act if yes else refused) is not None:
            chosen()
        self._focus()

    def link(self, word: str) -> bool:
        """Ctrl+click: opens `word` when it names a file, relative to the project's folder."""
        root = self.w.core.workspace.root
        links = find_links(word, [root], root)
        target = links[0][2] if links else file_url_target(word, root) or _plain_file(word, root)
        if target is not None:
            shell = self._current()
            self.w._open_link(target, shell.term.text if shell is not None else "")
        return target is not None

    def risky_paste(self, text: str) -> None:
        shell = self._current()
        if shell is None:
            return
        question = f"The shell runs these lines at once. Paste them?\n\n{paste_preview(text)}"
        self.ask(question, lambda: shell.term.paste(text))

    def _build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                self._hint.build(vb),
                vb.hstack(
                    lambda: (
                        vb.document_tabs(w.tm_tabs, w.tm_current, self._build_shell),
                        vb.vstack(w.tm_new, w.tm_more),
                    )
                ),
            )
        )

    def _build_shell(self, vb, name: str) -> None:
        if name in self._shells:
            vb.terminal(self._shells[name].term)
            if self._focus_built:  # the panel was in sight before its shell: not sooner
                self._focus_built = False
                self._focus()

    def build_name(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.tm_name_title), vb.widget(self.w.tm_name)))

    def build_confirm(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.tm_confirm_text), vb.hstack(lambda: (vb.spacer(), vb.widget(self.w.tm_no), vb.widget(self.w.tm_yes)))))

    def keys_changed(self) -> None:
        for shell in (*self._shells.values(), *self._spare):
            shell.term.set_app_keys(self._app_keys())

    def _app_keys(self) -> list[str]:
        return [key for id in _APP_KEYS if (key := self.w._keys.get(id))]

    def _connect(self, shell: _Shell) -> None:
        shell.term.on_exit(functools.partial(self._ended, shell))
        shell.term.on_link(self.link)
        shell.term.on_risky_paste(self.risky_paste)
        shell.term.on_copy(lambda _text: setattr(self.w.status, "value", f"A program in \u201c{shell.name}\u201d set the clipboard"))

    def _start(self, shell: _Shell, told: Callable[[int | None], None] | None = None) -> None:
        core = self.w.core
        root = core.workspace.root
        # A folder from elsewhere may ship an environment whose `ls` is not ls.
        trusted = Trust().trusts(root)
        environment = {**python_env(core), **project_environment(project_python(root), os.environ)} if trusted else {}
        folder, variables = shell.place or (str(root), {})
        command = shell.program or self._own_shell()
        shell.tell(None)
        shell.term.stop()
        shell.term.feed(_RESET)
        shell.told = told
        shell.started = time.monotonic()
        try:
            shell.term.run(command, cwd=folder, env={**environment, **variables})
        except (OSError, RuntimeError) as error:
            shell.term.feed(f"cannot start {command[0]}: {error}\r\n".encode())
            shell.tell(None)
        self._focus()

    def _ended(self, shell: _Shell, code: int) -> None:
        shell.tell(code)
        if self._shells.get(shell.name) is not shell:
            return
        if shell.place is not None or (code and time.monotonic() - shell.started < _STARTED_SECONDS):
            shell.term.feed(f"\r\n[ended with code {code}]\r\n".encode())
            return
        self.w.tm_tabs.erase(self.w.tm_tabs.to_list().index(shell.name))

    def _tabs_changed(self) -> None:
        """A tab was closed: its shell ends, or the tab comes back with a question when it is busy."""
        open_names = self.w.tm_tabs.to_list()
        for name in [name for name in self._shells if name not in open_names]:
            shell = self._shells[name]
            if shell.busy:
                self.w._post(lambda shell=shell: self._ask_close(shell))
            else:
                self._forget(shell)
        self._order = [name for name in self._order if name in self._shells]
        self._hint.show(not self._order)

    def _ask_close(self, shell: _Shell) -> None:
        if self._shells.get(shell.name) is not shell or shell.name in self.w.tm_tabs.to_list():
            return  # it ended, or was asked about, since
        order = self._order
        self.w.tm_tabs.replace_all(order)
        self._select(shell.name)

        def close() -> None:
            self._forget(shell)
            names = self.w.tm_tabs.to_list()
            if shell.name in names:
                self.w.tm_tabs.erase(names.index(shell.name))

        self.ask(f"A program is still running in \u201c{shell.name}\u201d. Close it?", close)

    def _forget(self, shell: _Shell) -> None:
        if self._shells.pop(shell.name, None) is None:
            return
        shell.tell(None)
        shell.term.stop()
        shell.term.feed(_RESET)
        self._spare.append(shell)

    def ask(self, question: str, act, refused=None) -> None:
        if self._refused is not None:  # the question before, left without an answer
            self._refused()
        self._confirmed, self._refused = act, refused
        self.w.tm_confirm_text.value = question
        self.w.tm_confirm.open = True

    def _ask_name(self) -> None:
        if (shell := self._current()) is not None:
            self.w.tm_name.value = shell.name
            self.w.tm_name_popup.open = True

    def _current(self) -> _Shell | None:
        names, index = self.w.tm_tabs.to_list(), self.w.tm_current.value
        return self._shells.get(names[index]) if 0 <= index < len(names) else None

    def _select(self, name: str) -> None:
        self.w.tm_current.value = self.w.tm_tabs.to_list().index(name)

    def _show(self) -> None:
        self.w._reveal_panel(PANEL)
        self._focus()

    def _focus(self) -> None:
        if not self._quiet and (shell := self._current()) is not None:
            self.w._post(shell.term.focus)  # once the panel is laid out


def _plain_file(word: str, root: pathlib.Path) -> str | None:
    name = word.strip("\"'`()[]<>,;:")
    if is_network_path(name):
        return None
    try:
        found = bool(name) and (root / name).is_file()
    except OSError:  # too long to be a file's name
        return None
    return f"{shown(resolve(name, root), root)}:0:0" if found else None
