"""A C or C++ file that the build does not compile is read with the command of another one: its errors may not be real, and one line
says so. Held by the window, `w`. Logic thread, but where it is said."""

from __future__ import annotations

import functools
import pathlib
from collections.abc import Collection

from candide.core.build_system import SET_UP
from candide.core.core import Core
from candide.core.trust import Trust
from candide.core.workspace import is_vendored
from candide.plugins.compile_commands import SOURCES, nearest_compiled, read_entries, users_of
from candide.ui.offers import Offer

_KEY = "build.unbuilt"
_FILES = {"meson": "meson.build", "cmake": "CMakeLists.txt"}


class UnbuiltFile:
    def __init__(self, window):
        self.w = window
        self._known: dict[str, bool] = {}  # whether the build leaves the file out
        self._left: set[str] = set()  # what the user knows about

    def build_changed(self) -> None:
        self._known = {}
        self.look()

    def look(self) -> None:
        """At the shown file, once it has errors."""
        path = self.w._path
        if path is None or not self._may_be(path):
            self.w._offers.withdraw(_KEY)
        elif path in self._known:
            self._say(path)
        else:
            asked = self.w._runner.submit(left_out, self.w.core, path)
            asked.add_done_callback(lambda done: self.w._post(functools.partial(self._answered, path, done)))

    def _may_be(self, path: str) -> bool:
        w = self.w
        if not path.endswith(SOURCES) or path in self._left or path in w._library or is_vendored(path) or w._meson.system not in SET_UP:
            return False
        return w.problems_source.errors([path])[path] > 0 and Trust().trusts(w.core.workspace.root)

    def _answered(self, path: str, done) -> None:
        self._known[path] = not done.cancelled() and done.exception() is None and done.result()
        if path == self.w._path:
            self._say(path)

    def _say(self, path: str) -> None:
        if not self._known[path]:
            self.w._offers.withdraw(_KEY)
            return
        text = f"The build does not compile {path}: some of the errors shown there may not be real."
        file = nearest_above(path, _FILES[self.w._meson.system], self.w.core.workspace.files())
        self.w._offers.make(Offer(_KEY, text, f"Open {file}", lambda: self.w._open(file), "Not now", kept=False, refuse=lambda: self._left.add(path)))


def left_out(core: Core, path: str) -> bool:
    """Any thread. Not one that a compiled file includes; nor when nothing says what is compiled."""
    try:
        entries = read_entries(core)
    except ValueError:
        return False
    users = users_of(core.module_map.uses()) if core.module_map is not None else {}
    return bool(entries) and nearest_compiled(path, entries, users) is None


def nearest_above(path: str, name: str, files: Collection[str]) -> str:
    """The file called `name` in the folder of `path`, or in the nearest one above it."""
    there = set(files)
    return next((found for folder in pathlib.PurePosixPath(path).parents if (found := (folder / name).as_posix()) in there), name)
