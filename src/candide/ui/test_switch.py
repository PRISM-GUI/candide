"""Go > Switch Code/Test: from a file to its tests, and back. Held by the window, `w`. UI thread, but where it is said."""

from __future__ import annotations

import functools
import pathlib
import threading

from candide.core.test_partners import importers, partners, subject_of


class TestSwitch:
    __test__ = False  # not one of pytest's

    def __init__(self, window):
        self.w = window

    def go(self) -> None:
        here = self.w._caret_location()
        if here is None:
            self.w.status.value = "Open a file first"
            return
        workspace = self.w.core.workspace
        files = workspace.files()
        if (found := partners(here.path, files)) or subject_of(here.path) is not None:
            self._offer(here, found)
        else:
            threading.Thread(target=self._look, args=(here, workspace.root, files), name="candide-tests-of", daemon=True).start()

    def _look(self, here, root: pathlib.Path, files: list[str]) -> None:
        """On a thread of its own: it reads the tests."""
        found = importers(root, here.path, files)
        self.w._post(lambda: self._offer(here, found, "The tests that import it: which one?"))

    def _offer(self, here, found: list[str], title: str = "Which one?") -> None:
        if len(found) > 1:
            self.w._quick.choose([(path, functools.partial(self._open, here, path)) for path in found], title)
        elif found:
            self._open(here, found[0])
        else:
            name = pathlib.PurePath(here.path).name
            self.w.status.value = f"No tests of {name}: none has its name, or imports it" if subject_of(here.path) is None else f"No file with the name that {name} is about"

    def _open(self, here, path: str) -> None:
        self.w._jumps.jumped(here)
        self.w._open(path)
