"""The window's menu bar: what the project has and what goes on decide which items show and which
are grey (menus.py says what each needs)."""

from __future__ import annotations

import sys
from collections.abc import Mapping

from candide.core.new_project import ANSWERS
from candide.ui import menus


class MenuBar:
    """Held by the window, `w`: its *_menu fields. UI thread only."""

    def __init__(self, window, keys: Mapping[str, str]):
        self.w = window
        self._keys = keys
        self._shown: dict[str, list] = {}
        self._has_cpp = False
        self._has_presets = False
        window.view_menu.on_choice(self._view_chosen)
        window.rv_active.observe(lambda _on: self.refresh())
        self.files_changed()

    def build(self, vb) -> None:
        for menu in menus.BAR:
            vb.visible_if(getattr(self.w, f"{menu}_there"), lambda menu=menu: vb.widget(getattr(self.w, menu)))
        vb.visible_if(self.w.has_own_keys, lambda: vb.widget(self.w.keys_menu))

    def files_changed(self) -> None:
        core = self.w.core
        suffixes = {path.rpartition(".")[2] for path in core.workspace.files()}
        languages = (core.languages.for_path(f"a.{suffix}") for suffix in suffixes)
        self._has_presets = bool({"CMakePresets.json", "CMakeUserPresets.json"} & set(core.workspace.files()))
        self._has_cpp = any(language is not None and language.name == "cpp" for language in languages)
        self.refresh()

    @property
    def _titles(self) -> dict[str, str]:
        return {title: name for name, title, _build in self.w.core.panels.entries()}

    def set_keys(self, keys: Mapping[str, str]) -> None:
        self._keys = keys
        self.refresh()
        self.w.keys_menu.items = menus.command_items(keys)
        self.w.has_own_keys.value = bool(self.w.keys_menu.items)

    def refresh(self) -> None:
        there = self._there()
        for menu, items in menus.BAR.items():
            shown = menus.prism_items(items, self._keys, there)
            if menu == "notebook_menu" and shown:
                shown += self.w._notebooks.kernel_items()
            if shown != self._shown.get(menu):
                self._shown[menu] = shown
                getattr(self.w, menu).items = shown
                getattr(self.w, f"{menu}_there").value = bool(shown)

    def _there(self) -> set[str]:
        """The needs met now (see menus.py)."""
        w = self.w
        panels = {f"panel.{name}" for name in self._titles.values()}
        pull = w._pulls is not None and w._pulls.active
        now = {
            "builds": w._meson.system is not None,
            "build_folders": w._meson.system in ("meson", "cmake"),
            "perf": sys.platform == "linux" and w._meson.system in ("meson", "cmake"),
            "runs": w.current_path is not None or w._meson.system in ("meson", "cmake"),
            "simulates": w._waves.there,
            "board": w._waves.there and bool(w.core.board),
            "no_build": w._meson.system is None,
            "presets": w._meson.system == "cmake" and self._has_presets,
            "cpp": self._has_cpp,
            "python": w._python is not None and w._python.there,
            "review": w.rv_active.value,
            "git": w._pulls is not None,
            "template": (w.core.workspace.root / ANSWERS).is_file(),
            "kept": w._kept.there,
            "pull": pull,
            "diff": pull or w.rv_active.value,
            "file": w.current_path is not None,
            "bookmarks": bool(w.core.bookmarks.paths()),
            "file_changes": w._changes.can_undo,
            "notebook": w._notebooks.shown() is not None,
            "tests": w._tests is not None,
            "debugging": w.core.debugger.state.status not in ("idle", "ended"),
        }
        return panels | {need for need, met in now.items() if met}

    def _view_chosen(self, label: str) -> None:
        actions = {
            "Terminal": self.w._terminals.toggle,
            "New Terminal": self.w._terminals.new,
            "Module Map": self.w._show_module_map,
            "Trends": self.w._show_trends,
            "Waves": self.w._waves.show,
            "Block Diagram": self.w._blocks.show,
            "Profile": self.w._profile.show,
            "Reset Layout": self.w._reset_layout,
        }
        if label in actions:
            actions[label]()
        else:
            self.w._reveal_panel(self._titles[label])
