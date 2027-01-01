"""The window's menu bar: what the project has and what goes on decide which items show and which
are grey (menus.py says what each needs)."""

from __future__ import annotations

import sys
import functools
from collections.abc import Mapping

from candide.core.build_system import CHECKED, COMPILED, OF_C, SET_UP, WIPED, WITH_TARGETS
from candide.core.commit_checks import CONFIG
from candide.core.new_project import ANSWERS
from candide.plugins.arduino_sketch import example_sketches, is_library
from candide.ui import menus
from candide.ui.window_commands import window_action

_TYPED_IN = {"agents": "ag_prompt", "debug_console": "debug_console_input", "search": "se_query"}
# Items that act with those of another menu than the one they are in.
_ACTS_IN = {
    "window.go_to_file": "file_menu",
    "window.command_palette": "file_menu",
    "window.find_in_files": "file_menu",
    "window.replace_in_files": "file_menu",
    "window.rename_symbol": "go_menu",
    "window.copy_github_link": "go_menu",
}
# What is shown or not, by its item: ticked when it is.
_SETTINGS = {
    "window.code_hints": "code_hints",
    "window.kept_headers": "kept_headers",
    "window.indent_guides": "indent_guides",
    "window.spaces_shown": "spaces_shown",
    "window.suggestions": "suggestions",
    "window.spelling": "spelling",
    "window.authors": "line_authors",
}


class MenuBar:
    """Held by the window, `w`: its *_menu fields. UI thread only."""

    def __init__(self, window, keys: Mapping[str, str]):
        self.w = window
        self._keys = keys
        self._shown: dict[str, list] = {}
        self._has_cpp = self._has_python = False
        self._has_presets = False
        for menu in menus.BAR:
            getattr(window, menu).on_choice(functools.partial(self._choose, menu))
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
        self._has_commit_checks = CONFIG in set(core.workspace.files())
        self._has_examples = is_library(core.workspace.root) and bool(example_sketches(core.workspace.files()))
        self._has_cpp = any(language is not None and language.name == "cpp" for language in languages)
        self._has_python = bool({"py", "ipynb"} & set(suffixes))
        self.w._window_tab.files_changed()
        self.w._cube.files_changed()
        self.w._crates.files_changed()
        self.w._folder_offer.files_changed()
        self.w._server_offer.files_changed()
        self._has_latex = "tex" in suffixes and core.papers is not None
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
        self.w._trends.offer(there)
        for menu, items in menus.BAR.items():
            shown = menus.prism_items(items, self._keys, there, self._on()) if menu != "debug_menu" or "panel.debug" in there else []
            if menu == "cells_menu" and "notebook" in there:
                shown += self.w._notebooks.kernel_items()
            if shown != self._shown.get(menu):
                self._shown[menu] = shown
                getattr(self.w, menu).items = shown
                getattr(self.w, f"{menu}_there").value = bool(shown)

    def _on(self) -> dict[str, bool]:
        settings, document = self.w.core.settings.current, self.w._documents.get(self.w._path)
        return {"window.wrap_lines": document is not None and document.wrap, **{id: getattr(settings, name) for id, name in _SETTINGS.items()}}

    def _there(self) -> set[str]:
        """The needs met now (see menus.py)."""
        panels = {f"panel.{name}" for name in self._titles.values()}
        return panels | {need for need, met in self.needs().items() if met}

    def needs(self) -> dict[str, bool]:
        """Each need and whether it is met now."""
        w, board = self.w, self.w.core.board.now
        pull = w._pulls is not None and w._pulls.active
        return {
            "builds": w._meson.system is not None,
            "build_folders": w._meson.system in SET_UP,
            "build_terminal": w._meson.system == "meson",
            "targets": w._meson.system in COMPILED,
            "programs": w._meson.system in WITH_TARGETS,
            "of_c": w._meson.system in OF_C,
            "find_errors": w._meson.system in (*OF_C, "go", "cargo"),
            "checks": w._meson.system in CHECKED,
            "wipes": w._meson.system in WIPED,
            "boards": w._meson.system in ("arduino", "platformio", "fpga"),
            "zephyr": w.core.firmware is not None and w.core.firmware.chooses_board(),
            "sketch": w._meson.system == "arduino",
            "examples": w._meson.system == "arduino" and self._has_examples,
            "profiles": w._meson.system == "cargo",
            "modules": w._meson.system == "go" and len(w._meson.call("folders") or []) > 1,
            "crates": w._crates.there,
            "perf": sys.platform == "linux" and w._meson.system in COMPILED,
            "prism": w._window_tab.there,
            "runs": w.current_path is not None or w._meson.system in WITH_TARGETS,
            "simulates": w._waves.there,
            "proofs": w._waves.has_proofs,
            "board": board is not None and bool(board.load),
            "board_debug": board is not None and bool(board.debug),
            "flash": board is not None and bool(board.flash),
            "no_build": w._meson.system is None,
            "cube": w._cube.there,
            "presets": w._meson.system == "cmake" and self._has_presets,
            "cpp": self._has_cpp,
            "latex": self._has_latex,
            "python": w._python is not None and (w._python.there or self._has_python),
            "review": w.rv_active.value,
            "git": w._pulls is not None,
            "commit_checks": w.core.commit_checks is not None and self._has_commit_checks,
            "github": w._github is not None and w.current_path is not None,
            "template": (w.core.workspace.root / ANSWERS).is_file(),
            "kept": w._kept.there,
            "pull": pull,
            "diff": pull or w.rv_active.value or w._git.has_steps(w.current_file.value),
            "file_diff": w._git.is_file_diff(w.current_file.value),
            "file": w.current_path is not None,
            "code": w.current_path is not None or w._notebooks.shown() is not None,
            "bookmarks": bool(w.core.bookmarks.paths()),
            "file_changes": w._changes.can_undo,
            "notebook": w._notebooks.shown() is not None,
            "script": w._scripts.takes(w.current_path),
            "requests": w._http.takes(w.current_path),
            "pieces": w._scripts.has_pieces,
            "cells": w._notebooks.shown() is not None or w._scripts.has_pieces,
            "tests": w._tests is not None,
            "memory": w.core.debugger.has_memory and w.core.debugger.state.status not in ("idle", "ended"),
            "instructions": w.core.debugger.has_instructions and w.core.debugger.state.status not in ("idle", "ended"),
            "debugging": w.core.debugger.state.status not in ("idle", "ended"),
            "debugged": w.core.debugger.state.status != "idle",
            **{f"agent.{at}": True for at in range(1, w._agents.tab_count() + 1)},
        }

    def actions(self) -> list[tuple[str, object]]:
        """What the menus offer now: "Edit: Toggle Comment  (Ctrl+/)" and what does it."""
        there = self._there()
        return [
            (self._said(menu, item), functools.partial(self._choose, menu, item.text))
            for menu, items in menus.BAR.items()
            for item in menus.flat(items)
            if item.id != "window.command_palette" and menus.usable(item, there)
        ]

    def _said(self, menu: str, item: menus.Item) -> str:
        text = f"{menu.removesuffix('_menu').capitalize()}: {item.text}".replace("&", "")
        key = self._keys.get(item.id, "")
        return f"{text}  ({key})" if key else text

    def _choose(self, menu: str, label: str) -> None:
        w, text = self.w, label.replace("&", "")
        id = menus.id_of(menu, text)
        action = window_action(id)
        if action is not None:
            action(w)
            return
        {
            "file_menu": w._menu_chosen,
            "edit_menu": w._edit_chosen,
            "view_menu": self._view_chosen,
            "go_menu": w._go_chosen,
            "build_menu": w._build_chosen,
            "run_menu": w._run_chosen,
            "debug_menu": w._debug.chosen,
            "cells_menu": w._cells_chosen,
        }[_ACTS_IN.get(id, menu)](text)

    def _view_chosen(self, label: str) -> None:
        actions = {
            "Terminal": self.w._terminals.toggle,
            "New Terminal": self.w._terminals.new,
            "Start Page": self.w._start.show,
            "Module Map": self.w._show_module_map,
            "Trends": self.w._show_trends,
            "Waves": self.w._waves.show,
            "Block Diagram": self.w._blocks.show,
            "Chip": self.w._chip.show,
            "Profile": self.w._profile.show,
            "Candide Console": self.w._consoles.show_scripting,
            "Reset Layout": self.w._kept_layout.reset_layout,
            "Show or Hide the Last Panel": self.w._toggle_panel,
            "Move Tab to the Other Side": lambda: self.w._move_tab(self.w.current_file.value),
        }
        if label in actions:
            actions[label]()
        elif label in menus.AGENT_TABS:
            self.w._agents.go_to_tab(menus.AGENT_TABS.index(label))
        else:
            panel = self._titles[label]
            self.w._reveal_panel(panel)
            if panel == "console":
                self.w._scripts.focus_console()
            elif panel in _TYPED_IN:
                getattr(self.w, _TYPED_IN[panel]).focus()
