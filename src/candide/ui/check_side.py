"""Build > Check the Code: Cargo's and Go's linters read the whole project; clang-tidy takes seconds a file, so which files is asked.
Held by the window, `w`. UI thread."""

from __future__ import annotations

import functools

from candide.core import clang_tidy
from candide.core.build_system import SET_UP
from candide.core.trust import Trust
from candide.ui.offers import Offer

_OFFER = "clang-tidy"
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++", ".h", ".hh", ".hpp", ".hxx")


class CheckSide:
    def __init__(self, window):
        self.w = window

    def choose(self) -> None:
        if self.w._meson.system not in SET_UP:
            self._check()
        elif not Trust().trusts(self.w.core.workspace.root):
            self.w._git.ask_trust()
        elif self._has_program():
            rows = [(said, functools.partial(self._check, files)) for said, files in self._choices()]
            self.w._quick.choose(rows, "Look for mistakes with clang-tidy in which files?")

    def _choices(self) -> list[tuple[str, list[str] | None]]:
        shown = self.w._path if self.w._path and self.w._path.endswith(_SOURCES) and self.w._path not in self.w._library else None
        changed = [path for path in self.w._git.changed if path.endswith(_SOURCES)]
        return [
            *([(f"The files changed since the last commit ({len(changed)})", changed)] if changed else []),
            *([(f"{shown}", [shown])] if shown else []),
            ("The whole project: seconds for each file", None),
        ]

    def _check(self, files: list[str] | None = None) -> None:
        self.w._run_command(self.w._meson.command("check"), worker=self.w.core.builder, **({"files": files} if files else {})).add_done_callback(
            lambda _done: self.w._post(self._show)
        )

    def _show(self) -> None:
        if any(fact.source == "build.check" for fact in self.w.core.facts.all("diagnostic")):
            self.w._reveal_panel("problems")

    def _has_program(self) -> bool:
        if clang_tidy.program(self.w.core.workspace.root) is not None:
            return True
        text = "clang-tidy, which looks for mistakes in C and C++, is not installed."
        self.w._offers.make(Offer(_OFFER, text, "Install", self._install, "Not now", kept=False, first=True))
        return False

    def _install(self) -> None:
        self.w._run_command("cpp.install_clang_tidy", worker=self.w._installer).add_done_callback(lambda done: self.w._post(lambda: self._installed(done)))

    def _installed(self, done) -> None:
        if not done.cancelled() and done.exception() is None:
            self.choose()
