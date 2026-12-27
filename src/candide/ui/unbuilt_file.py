"""A C or C++ file that the build does not compile is read with the command of another one: its errors may not be real, and one line
says so. Held by the window, `w`. Logic thread, but where it is said."""

from __future__ import annotations

import functools
import pathlib
from collections.abc import Collection

from candide.core.build_sources import own_project_of, source_of, sources_of
from candide.core.build_system import SET_UP, build_system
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
        self._own: dict[str, str | None] = {}  # the project below the top that a file left out is part of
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
            asked = self.w._runner.submit(_found_out, self.w.core, path)
            asked.add_done_callback(lambda done: self.w._post(functools.partial(self._answered, path, done)))

    def _may_be(self, path: str) -> bool:
        w = self.w
        if not path.endswith(SOURCES) or path in self._left or path in w._library or is_vendored(path) or w._meson.system not in SET_UP:
            return False
        return w.problems_source.errors([path])[path] > 0 and Trust().trusts(w.core.workspace.root)

    def _answered(self, path: str, done) -> None:
        self._known[path], self._own[path] = (False, None) if done.cancelled() or done.exception() is not None else done.result()
        if path == self.w._path:
            self._say(path)

    def _say(self, path: str) -> None:
        if not self._known[path]:
            self.w._offers.withdraw(_KEY)
            return
        if (other := of_another(self.w.core, path)) is not None:
            self._offer_its_own(path, other)
            return
        if (own := self._own[path]) is not None:
            self._offer_its_window(path, own)
            return
        text = f"The build does not compile {path}: some of the errors shown there may not be real."
        file = nearest_above(path, _FILES[self.w._meson.system], self.w.core.workspace.files())
        self.w._offers.make(Offer(_KEY, text, f"Open {file}", lambda: self.w._open(file), "Not now", kept=False, refuse=lambda: self._left.add(path)))

    def _offer_its_window(self, path: str, folder: str) -> None:
        text = f"{path} is part of {folder}, a project of its own that this build leaves out: some of the errors shown there may not be real."
        act = functools.partial(self.w._new_project.launch, self.w.core.workspace.root / folder)
        self.w._offers.make(Offer(_KEY, text, f"Open {folder} in its own window", act, "Not now", kept=False, refuse=lambda: self._left.add(path)))

    def _offer_its_own(self, path: str, source: str) -> None:
        w = self.w
        active = w.core.workspace.active_build.name
        folder = next((each.name for system in w.core.workspace.build_systems for each in system.folders() if source_of(w.core.workspace, each) == source), None)
        text = f"{path} is part of {source}, and {active} is what is built: some of the errors shown there may not be real."
        button = f"Set up {source}\u2026" if folder is None else f"Use {folder}"
        act = w._meson.show_setup if folder is None else functools.partial(w._run_command, w._meson.command("select"), name=folder)
        w._offers.make(Offer(_KEY, text, button, act, "Not now", kept=False, refuse=lambda: self._left.add(path)))


def _found_out(core: Core, path: str) -> tuple[bool, str | None]:
    """Any thread. Whether the build leaves the file out, and the project of its own that has it."""
    out = left_out(core, path)
    return out, own_project_of(core.workspace.root, core.workspace.files(), path) if out else None


def of_another(core: Core, path: str) -> str | None:
    """The folder with a build of its own that has the file, when the active build folder is made from another."""
    active, system = core.workspace.active_build, build_system(core)
    if active is None or system not in _FILES:
        return None
    sources = sources_of(core.workspace.root, core.workspace.files(), _FILES[system])
    source = next((each for each in sources if path.startswith(f"{each}/")), None)
    return source if source_of(core.workspace, active) != source else None


def left_out(core: Core, path: str) -> bool:
    """Any thread. Not one that a compiled file includes; nor when nothing says what is compiled."""
    try:
        entries = read_entries(core)
    except ValueError:
        entries = []
    if not entries:
        return of_another(core, path) is not None
    users = users_of(core.module_map.uses()) if core.module_map is not None else {}
    return nearest_compiled(path, entries, users) is None


def nearest_above(path: str, name: str, files: Collection[str]) -> str:
    """The file called `name` in the folder of `path`, or in the nearest one above it."""
    there = set(files)
    return next((found for folder in pathlib.PurePosixPath(path).parents if (found := (folder / name).as_posix()) in there), name)
