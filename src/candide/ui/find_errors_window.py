"""Run > Find Memory Errors: the tests built with the compiler's checks, in a build folder of their own, a Go project's tests with
go's own detector of races, a Rust project's in Miri, or one program under valgrind. What they find is in Problems. Held by the
window, `w`. UI thread."""

from __future__ import annotations

import functools
import pathlib
import sys

from candide.core import programs
from candide.core.build_system import SET_UP
from candide.core.memory_checks import folder_of, is_watched_folder
from candide.core.trust import Trust
from candide.ui.offers import Offer

_BACK = "back from the checks"
_MEMORY = "All tests: memory errors, leaks, undefined behaviour"
_THREADS = "All tests: data races between threads"
_FOUND_BY_ITS_OWN_TOOL = {"go": "go.find_races", "cargo": "cargo.find_errors"}  # there is nothing to choose


class FindErrorsSide:
    def __init__(self, window):
        self.w = window

    def choose(self) -> None:
        if (command := _FOUND_BY_ITS_OWN_TOOL.get(self.w._meson.system)) is not None:
            self._watch(command)
            return
        if not self.w._meson.has_folder(self.choose):
            return
        kinds = {_MEMORY: "memory"} | ({} if sys.platform == "win32" else {_THREADS: "threads"})
        kinds = kinds if self.w._meson.system in SET_UP else {}  # they build a second time, with other options
        rows = [(f"{said}  (builds in {folder_of(kind)})", functools.partial(self.check_tests, kind)) for said, kind in kinds.items()]
        if self.has_valgrind():
            rows += [(f"{name}: memory errors, with valgrind", functools.partial(self.check_program, name)) for name in self.w._executables()]
        if not rows:
            self.w.status.value = "Memory errors of a Makefile's programs are found with valgrind, once it is installed and they are built"
            return
        self.w._quick.choose(rows, "What should be watched as it runs?")

    def check_tests(self, kind: str) -> None:
        if not self._trusted():
            return
        active = self.w.core.workspace.active_build
        before = active.name if active and not is_watched_folder(pathlib.PurePath(active.name).name) else ""
        future = self.w._run_command(self.w._meson.command("find_errors"), worker=self.w.core.builder, kind=kind)
        future.add_done_callback(lambda done: self.w._post(lambda: self._checked(done, before)))

    def has_valgrind(self) -> bool:
        return programs.find("valgrind", outside=[self.w.core.workspace.root]) is not None

    def check_program(self, name: str) -> None:
        self._watch("run.find_errors", target=name)

    def check_test(self, name: str) -> None:
        self._watch("run.find_test_errors", name=name)

    def _watch(self, command: str, **what: str) -> None:
        if not self._trusted():
            return
        self.w._reveal_panel("run")
        future = self.w._run_command(command, worker=self.w.core.builder, **what)
        future.add_done_callback(lambda _done: self.w._post(self._show_problems))

    def _trusted(self) -> bool:
        """Asks when it is not: these run the project's code."""
        trusted = Trust().trusts(self.w.core.workspace.root)
        if not trusted:
            self.w._git.ask_trust()
        return trusted

    def _checked(self, done, before: str) -> None:
        if done.cancelled() or done.exception() is not None:
            return
        self._show_problems()
        now = self.w.core.workspace.active_build
        if before and now is not None and is_watched_folder(pathlib.PurePath(now.name).name):
            text = f"The tests ran in {pathlib.PurePath(now.name).name}, where programs are watched, and slow."
            self.w._offers.make(Offer(_BACK, text, f"Back to {before}", functools.partial(self._back, before), "Stay there", kept=False, first=True))

    def _back(self, folder: str) -> None:
        self.w._run_command(self.w._meson.command("select"), name=folder)

    def _show_problems(self) -> None:
        if self.w.problems_source.has_errors():
            self.w._reveal_panel("problems")
