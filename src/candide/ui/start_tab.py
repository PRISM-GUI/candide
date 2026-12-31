"""The Start page: what the project has, what to do first in it, with the keys, and the files opened last or to begin with. It shows where no
file is open, and as a tab when it is asked for."""

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping
from typing import NamedTuple

import prism

from candide.core.first_files import first_files
from candide.ui import panel_icons
from candide.ui.action_lines import Line, Section
from candide.ui.file_icons import icon_for
from candide.ui.project_summary import ProjectSummary
from candide.ui.quick_open import displayable

START_KEY = "start:"  # its tab among the files; no file in the workspace is named so
_MOST_FILES = 10


class _Do(NamedTuple):
    text: str
    action: str  # the menu item whose key shows
    icon: str
    run: Callable[[object], None]  # of the window, `w`


_DO = (
    _Do("Go to File", "window.go_to_file", panel_icons.FILES, lambda w: w._menu_chosen("Go to File\u2026")),
    _Do("Find in Files", "window.find_in_files", panel_icons.SEARCH, lambda w: w._menu_chosen("Find in Files\u2026")),
    _Do("Go to Symbol", "window.go_to_project_symbol", panel_icons.SYMBOLS, lambda w: w._go_chosen("Go to Symbol in Project\u2026")),
    _Do("Command Palette", "window.command_palette", panel_icons.PALETTE, lambda w: w._menu_chosen("Command Palette\u2026")),
    _Do("Ask an Agent", "view.agents", panel_icons.AGENTS, lambda w: w._reveal_panel("agents")),
    _Do("Open a Terminal", "window.terminal", panel_icons.TERMINAL, lambda w: w._terminals.toggle()),
    _Do("New Project", "window.new_project", panel_icons.NEW_PROJECT, lambda w: w._menu_chosen("New Project\u2026")),
    _Do("Settings", "window.settings", panel_icons.SETTINGS, lambda w: w._menu_chosen("Settings\u2026")),
    _Do("Set Up Tools", "window.set_up", panel_icons.MESON, lambda w: w._setup.show()),
)


class StartTab:
    """Held by the window, `w`. UI thread only."""

    def __init__(self, window, keys: Mapping[str, str]):
        self.w = window
        self.found = Section(window, "found", "This project")
        self.do = Section(window, "do", "Start here")
        self.files = Section(window, "files", "Recent files")
        self.project = ProjectSummary(window, self.found.show)
        self.set_keys(keys)
        self.project.refresh()
        window.start_button.observe(lambda _clicks: self.show())

    def show(self) -> None:
        """Among the open files; without one it is already there."""
        if self.w.open_files.to_list():
            self.w._open_tool_tab(START_KEY)

    def set_keys(self, keys: Mapping[str, str]) -> None:
        panels = {name for name, _title, _build in self.w.core.panels.entries()}
        there = [do for do in _DO if do.action != "view.agents" or "agents" in panels]
        self.do.show([Line(do.text, "", do.icon, functools.partial(do.run, self.w), prism.shortcut_text(keys.get(do.action, ""))) for do in there])

    def show_files(self, opened: list[str]) -> None:
        """Those opened last; in a project where none was yet, the ones to begin with."""
        if opened:
            self._list("Recent files", opened)
            return
        self.w._runner.submit(first_files, self.w.core.workspace.root).add_done_callback(
            lambda done: self.w._post(lambda: self._show_first(done.result())) if not done.cancelled() else None
        )

    def _show_first(self, paths: list[str]) -> None:
        if not self.w._recent:  # none was opened while they were looked for
            self._list("Files to begin with", paths)

    def _list(self, title: str, paths: list[str]) -> None:
        self.files.title.value = title

        def line(path: str) -> Line:
            folder, _, name = displayable(path).rpartition("/")
            return Line(name, folder, icon_for(name), lambda: self.w._see(path))

        self.files.show([line(path) for path in paths[:_MOST_FILES]])

    def build(self, vb) -> None:
        columns = lambda: (vb.vstack(lambda: (self.found.build(vb), self.files.build(vb))), vb.vstack(lambda: self.do.build(vb)))  # noqa: E731
        vb.scroll(lambda: vb.vstack(lambda: (vb.widget(self.w.start_title), vb.hstack(columns))))
