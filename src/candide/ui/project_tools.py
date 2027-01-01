"""What the window has for the project's build systems and for its tests, as they come and go with the project's files: their panels, and
what the menus say. Logic thread. Held by the window, `w`."""

from __future__ import annotations

import functools

from candide.core.build_system import WITH_TARGETS, WITH_TESTS, title_of
from candide.plugins.pytest_tests import has_tests
from candide.ui import panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.meson_window import more_items
from candide.ui.tests_panel import PANEL as TESTS
from candide.ui.tests_panel import TestsSide


class ProjectTools:
    def __init__(self, window):
        self.w = window
        panels = window.core.panels
        for name in WITH_TARGETS:  # all: the dock takes its panels once
            panels.add(name, title_of(name), functools.partial(self._build, name), area="right", icon=panel_icons.MESON)
            panels.leave_out(name)
        panels.add(TESTS, "Tests", self._build_tests, area="right", icon=panel_icons.TESTS)
        panels.leave_out(TESTS)
        window._unsubscribers.append(window.core.plugins_by_files.observe(lambda: window._post(self._changed)))

    # The dock builds all its panels once as it starts, those left out too, and again each time one is shown.

    def _build(self, name: str, vb) -> None:
        if name == self.w._meson.system:
            self.w._meson.build_panel(vb)

    def _build_tests(self, vb) -> None:
        if self.w._tests is not None:
            self.w._tests.build_panel(vb)

    def start(self) -> None:
        """Before the window has its layout."""
        for name in self._used():
            self.w.core.panels.let_in(name)

    def files_changed(self) -> None:
        """A first test of pytest's comes without any build system."""
        if self._tests_come():
            self.w.let_in_panel(TESTS)
            self.w._meson.refresh()

    def _changed(self) -> None:
        w, used = self.w, self._used()
        for name in (*WITH_TARGETS, TESTS):
            if name not in used:
                w.put_away_panel(name)
        for name in used:
            w.let_in_panel(name)
        w._meson.system_changed()
        w._consoles.system_changed()
        w._menu_bar.files_changed()
        w._start.project.refresh()
        w._setup.start()
        w._git.tools_changed()

    def _used(self) -> list[str]:
        system = self.w._meson.system
        self._tests_come()
        return [*([system] if system in WITH_TARGETS else []), *([TESTS] if self.w._tests is not None else [])]

    def _tests_come(self) -> bool:
        """Whether the project has tests for the first time. The panel stays when they go: it says that there is none."""
        w, core = self.w, self.w.core
        system = w._meson.system if w._meson.system in WITH_TESTS else None
        by_pytest = core.tests is not None and has_tests(core.workspace.root, core.own_files(), w._meson.system)
        if w._tests is not None:
            w._tests.run_by(system, by_pytest)
            return False
        if system is None and not by_pytest:
            return False
        w._tests = TestsSide(w, copy_text)
        w._tests.run_by(system, by_pytest)
        return True
