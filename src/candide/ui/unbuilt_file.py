"""A C or C++ file that the build does not compile is read with the command of another one: its errors may not be real, and one line
says so. Held by the window, `w`. Logic thread, but where it is said."""

from __future__ import annotations

import functools
import pathlib
from collections.abc import Collection

from candide.core.build_sources import sources_of
from candide.core.build_system import SET_UP
from candide.core.core import Core
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, is_vendored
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
        if (other := self._source_of(path)) is not None:
            self._offer_its_own(path, other)
            return
        text = f"The build does not compile {path}: some of the errors shown there may not be real."
        file = nearest_above(path, _FILES[self.w._meson.system], self.w.core.workspace.files())
        self.w._offers.make(Offer(_KEY, text, f"Open {file}", lambda: self.w._open(file), "Not now", kept=False, refuse=lambda: self._left.add(path)))


    def _source_of(self, path: str) -> str | None:
        """The folder with a build of its own that has the file, when the active build folder is made from another."""
        core = self.w.core
        sources = sources_of(core.workspace.root, core.workspace.files(), _FILES[self.w._meson.system])
        source = next((each for each in sources if path.startswith(f"{each}/")), None)
        active = core.workspace.active_build
        return source if source is not None and active is not None and made_from(core, active) != source else None

    def _offer_its_own(self, path: str, source: str) -> None:
        w = self.w
        active = w.core.workspace.active_build.name
        folder = next((each.name for system in w.core.workspace.build_systems for each in system.folders() if made_from(w.core, each) == source), None)
        text = f"{path} is part of {source}, and {active} is what is built: some of the errors shown there may not be real."
        button = f"Set up {source}\u2026" if folder is None else f"Use {folder}"
        act = w._meson.show_setup if folder is None else functools.partial(w._run_command, w._meson.command("select"), name=folder)
        w._offers.make(Offer(_KEY, text, button, act, "Not now", kept=False, refuse=lambda: self._left.add(path)))


def made_from(core: Core, folder: BuildFolder) -> str | None:
    """Which folder of the project a build folder is made from."""
    said = (system.made_from(folder.path) for system in core.workspace.build_systems if hasattr(system, "made_from"))
    return next(filter(None, said), None)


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
