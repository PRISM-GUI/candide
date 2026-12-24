"""The Start tab: what the project has, what to do first in it, with the keys, and the files opened last."""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple

import prism

from candide.ui import panel_icons
from candide.ui.file_icons import icon_for
from candide.ui.project_summary import ProjectSummary
from candide.ui.quick_open import displayable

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
    """Held by the window, `w`: its start_* fields. UI thread only."""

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
        self.project = ProjectSummary(window, self._changed)
        self._opened: set[int] = set()
        window.start_tree.observe_selection(self._chosen)
        self.set_keys(keys)
        self.project.refresh()

    def _chosen(self, nodes: list[int]) -> None:
        """One click is enough; the row does not stay selected, to be clicked again."""
        if nodes:
            self.w.start_tree.selected = None
            self.w.start_rows.activate(nodes[0])

    def _changed(self) -> None:
        """A section opens the first time it shows, and stays as the user leaves it."""
        self.w.start_tree.refresh()
        new = set(self.w.start_rows.shown()) - self._opened
        self._opened |= new
        self.w.start_tree.expand_all(sorted(new))

    def set_keys(self, keys: Mapping[str, str]) -> None:
        panels = {name for name, _title, _build in self.w.core.panels.entries()}
        there = [do for do in _DO if do.action != "view.agents" or "agents" in panels]
        self.w.start_do_rows.show_noted(
            [(do.text, prism.shortcut_text(keys.get(do.action, "")), do.icon) for do in there], [self._acts[do.action] for do in there]
        )
        self._changed()

    def show_files(self, paths: list[str]) -> None:
        def row(path: str) -> tuple[str, str, str]:
            folder, _, name = displayable(path).rpartition("/")
            return name, folder, icon_for(name)

        paths = paths[:_MOST_FILES]
        self.w.start_files_rows.show_noted([row(path) for path in paths], [lambda path=path: self.w._open(path) for path in paths])
        self._changed()

    def build(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.start_title), vb.tree(self.w.start_tree, detail=False)))
