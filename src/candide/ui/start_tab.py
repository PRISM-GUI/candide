"""The Start page: what the project has, what to do first in it, with the keys, and the files opened last. It shows where no
file is open, and as a tab when it is asked for."""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

import prism

from candide.ui import panel_icons
from candide.ui.action_lines import Line, Section
from candide.ui.file_icons import icon_for
from candide.ui.project_summary import ProjectSummary
from candide.ui.quick_open import displayable

START_KEY = "start:"  # its tab among the files; no file in the workspace is named so
_MOST_FILES = 10


class _Do(NamedTuple):
    text: str
    action: str  # the menu item whose key shows, and whose window method runs
    icon: str


_DO = (
    _Do("Go to File", "window.go_to_file", panel_icons.FILES),
    _Do("Find in Files", "window.find_in_files", panel_icons.SEARCH),
    _Do("Go to Symbol", "window.go_to_project_symbol", panel_icons.SYMBOLS),
    _Do("Command Palette", "window.command_palette", panel_icons.PALETTE),
    _Do("Ask an Agent", "view.agents", panel_icons.AGENTS),
    _Do("Open a Terminal", "window.terminal", panel_icons.TERMINAL),
    _Do("New Project", "window.new_project", panel_icons.NEW_PROJECT),
    _Do("Settings", "window.settings", panel_icons.SETTINGS),
    _Do("Set Up Tools", "window.set_up", panel_icons.MESON),
)


class StartTab:
    """Held by the window, `w`. UI thread only."""

    def __init__(self, window, keys: Mapping[str, str]):
        self.w = window
        self._acts = {
            "window.go_to_file": lambda: window._menu_chosen("Go to File\u2026"),
            "window.find_in_files": lambda: window._menu_chosen("Find in Files\u2026"),
            "window.go_to_project_symbol": lambda: window._go_chosen("Go to Symbol in Project\u2026"),
            "window.command_palette": lambda: window._menu_chosen("Command Palette\u2026"),
            "view.agents": lambda: window._reveal_panel("agents"),
            "window.terminal": window._terminals.toggle,
            "window.new_project": lambda: window._menu_chosen("New Project\u2026"),
            "window.settings": lambda: window._menu_chosen("Settings\u2026"),
            "window.set_up": lambda: window._setup.show(),
        }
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
        self.do.show([Line(do.text, "", do.icon, self._acts[do.action], prism.shortcut_text(keys.get(do.action, ""))) for do in there])

    def show_files(self, paths: list[str]) -> None:
        def line(path: str) -> Line:
            folder, _, name = displayable(path).rpartition("/")
            return Line(name, folder, icon_for(name), lambda: self.w._see(path))

        self.files.show([line(path) for path in paths[:_MOST_FILES]])

    def build(self, vb) -> None:
        columns = lambda: (vb.vstack(lambda: (self.found.build(vb), self.files.build(vb))), vb.vstack(lambda: self.do.build(vb)))  # noqa: E731
        vb.scroll(lambda: vb.vstack(lambda: (vb.widget(self.w.start_title), vb.hstack(columns))))
