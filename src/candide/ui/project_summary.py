"""What Candide found in the project, on the Start tab: one row each, with what is left to do; a click goes there.
UI thread only."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from candide.core.build_system import title_of
from candide.ui import panel_icons
from candide.ui.action_lines import Line
from candide.ui.meson_panel import profile_said


_BUILDS = {"cargo": f"builds {profile_said('{}')}", "go": "build, check and run it", "node": "its scripts", "make": "build and run what its Makefile makes"}


class ProjectSummary:
    def __init__(self, window, show: Callable[[Sequence[Line]], None]):
        self.w, self._show = window, show
        self._shown: list[tuple[str, str, str]] = []

    def refresh(self) -> None:
        found = [each for each in (self._trust(), self._build(), self._python(), self._tests(), self._github(), self._tools()) if each]
        rows = [(each.text, each.note, each.icon) for each in found]
        if rows == self._shown:
            return
        self._shown = rows
        self._show(found)

    def _trust(self) -> Line | None:
        git = self.w._git
        if not git.repository or git.git is not None:
            return None
        return Line("Git, GitHub and agents are off", "trust this folder to use them", panel_icons.CHANGES, git.ask_trust)

    def _build(self) -> Line | None:
        w, system = self.w, self.w._meson.system
        if system is None:
            return None
        if system == "fpga":
            return Line(title_of(system), "simulate its test benches", panel_icons.BUILD, w._waves.simulate)
        if w._meson.wants_trust:
            return Line(title_of(system), "trust this folder to build it", panel_icons.MESON, w._git.ask_trust)
        folder, firmware = w.core.workspace.active_build, w.core.firmware
        title = w.core.board.now.title if w.core.board.now else title_of(system)
        if system in ("arduino", "platformio"):
            return Line(title, "build it, then Build > Load into the Board", panel_icons.MESON, lambda: w._build_chosen("Build"))
        if folder is None and firmware is not None and firmware.sets_itself_up():
            return Line(title, "build it, then Build > Load into the Board", panel_icons.MESON, lambda: w._build_chosen("Build"))
        if folder is None and firmware is not None and firmware.chooses_board():
            return Line(title, "choose a board to build it", panel_icons.MESON, lambda: w._build_chosen("Build for a Board\u2026"))
        if folder is None:
            return Line(title, "no build folder: set one up", panel_icons.MESON, lambda: w._build_chosen("New Build Folder\u2026"))
        return Line(title, _BUILDS.get(system, "builds in {}").format(folder.name), panel_icons.MESON, lambda: w._reveal_panel(system))

    def _python(self) -> Line | None:
        side = self.w._python
        if side is None or not side.there:
            return None
        return Line("Python", side.summary, panel_icons.CONSOLE, side.show)

    def _tests(self) -> Line | None:
        w = self.w
        return Line("Tests", "run and follow them", panel_icons.TESTS, lambda: w._reveal_panel("tests")) if w._tests is not None else None

    def _github(self) -> Line | None:
        w = self.w
        if w._github is None:
            return None
        return Line("GitHub", "issues, pull requests, CI", panel_icons.GITHUB, lambda: w._reveal_panel("github"))

    def _tools(self) -> Line | None:
        needed = self.w._setup.needed
        if not needed:
            return None
        return Line("Not installed", ", ".join(check.title for check in needed), panel_icons.PROBLEMS, self.w._setup.show)
