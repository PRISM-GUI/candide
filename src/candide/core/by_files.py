"""The plugins that a project has by its files, as those of the build systems: each is asked when the folder opens, and again when a file that
matters comes, goes or changes. So they start and stop while the project is open, and nobody has to open it again."""

from __future__ import annotations

import fnmatch
import logging
import re
import threading
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from candide.core.build_system import with_folders

if TYPE_CHECKING:
    from candide.core.core import Core
    from candide.core.workspace import BuildFolder

_LOGGER = logging.getLogger(__name__)
_SETTLE_SECONDS = 0.3  # several files are written together, and one may be away while it is saved
_MOST_ROUNDS = 4  # one that comes or goes may bring or take another with it, as make leaves a project to CMake

Stop = Callable[[], None]


@dataclass(frozen=True)
class ByFiles:
    """The `activate` of such a plugin."""

    wanted: Callable[[Core], Hashable | None]  # what it is started for, None: not in this project. With another answer it starts again
    start: Callable[[Core, Hashable], Stop | None]
    files: tuple[str, ...]  # patterns of names: the files whose text its answer depends on. That a file is there or not is always looked at

    def __call__(self, core: Core) -> Stop | None:
        """Once, for a core without `plugins_by_files`."""
        found = self.wanted(core)
        return None if found is None else self.start(core, found)


class _Plugin:
    def __init__(self, core: Core, name: str, by_files: ByFiles):
        self._core, self.name, self._by_files = core, name, by_files
        self._for: Hashable | None = None  # what it was started for; None while it is not
        self._stop: Stop | None = None
        self._commands: list[str] = []

    def end(self) -> bool:
        """Whether it was there and had to go."""
        if self._for is None or self._wanted() == self._for:
            return False
        self.leave()
        return True

    def begin(self) -> bool:
        """Whether it was not there and came."""
        if self._for is not None or (found := self._wanted()) is None:
            return False
        with self._core.commands.gathered() as self._commands:
            try:
                self._stop = self._by_files.start(self._core, found)
            except Exception:  # the next look tries again
                self._core.commands.remove(self._commands)
                raise
        self._for = found
        return True

    def leave(self) -> None:
        self.stop()
        self._core.commands.remove(self._commands)

    def stop(self) -> None:
        stop, self._stop, self._for = self._stop, None, None
        try:
            if stop is not None:
                stop()
        except Exception:
            _LOGGER.exception("plugin %s did not stop well", self.name)

    def _wanted(self) -> Hashable | None:
        return self._by_files.wanted(self._core)


class PluginsByFiles:
    """`core.plugins_by_files`. They start and stop on a worker, one change of the files at a time."""

    def __init__(self, core: Core):
        self._core = core
        self._plugins: list[_Plugin] = []
        self._texts = re.compile("(?!)")  # matches the names of the files whose text matters
        self._patterns: tuple[str, ...] = ()
        self._there: set[str] = set()
        self._looking = threading.RLock()
        self._later = threading.Timer(0, lambda: None)
        self._is_waiting = threading.Event()  # a look will come, and has read nothing yet
        self._closed = False
        self._observers: list[Callable[[], None]] = []
        self._unwatch: Stop = lambda: None

    def add(self, name: str, by_files: ByFiles) -> None:
        """Started now if the project has it. Raises what its start raises."""
        plugin = _Plugin(self._core, name, by_files)
        self._plugins.append(plugin)
        self._patterns += by_files.files
        self._texts = re.compile("|".join(map(fnmatch.translate, self._patterns)) or "(?!)")
        plugin.begin()

    def watch(self) -> None:
        self._there = set(self._core.workspace.files())
        unwatch = (self._core.workspace.observe(self._files_changed), self._core.workspace.observe_repository(self._look_soon))
        self._unwatch = lambda: [stop() for stop in unwatch]

    def observe(self, changed: Callable[[], None]) -> Stop:
        """`changed` is called on a worker once some came or went."""
        self._observers.append(changed)
        return lambda: self._observers.remove(changed) if changed in self._observers else None

    def look(self) -> None:
        """Not on the window's thread: reads the project's files."""
        with self._looking:
            if self._closed:
                return
            rounds = 0
            while rounds < _MOST_ROUNDS and self._round():
                rounds += 1
            if rounds:
                self._use_a_folder_of_the_build()
                self._tell()

    def stop(self) -> None:
        self._unwatch()
        with self._looking:
            self._closed = True
            self._later.cancel()
            for plugin in reversed(self._plugins):
                plugin.stop()

    def _round(self) -> bool:
        """Those that go first: what they give back would else take the place of what the others bring."""
        gone = [plugin for plugin in self._plugins if self._tried(plugin, plugin.end)]
        came = [plugin for plugin in self._plugins if self._tried(plugin, plugin.begin)]
        return bool(gone or came)

    def _tried(self, plugin: _Plugin, act: Callable[[], bool]) -> bool:
        try:
            return act()
        except Exception as error:
            _LOGGER.exception("plugin %s failed", plugin.name)
            self._core.plugin_failures.append((plugin.name, str(error)))
            return False

    def _files_changed(self, paths: set[str]) -> None:
        before, self._there = self._there, set(self._core.workspace.files())
        if paths & (before ^ self._there) or any(self._texts.match(path.rpartition("/")[2]) for path in paths):
            self._look_soon()

    def _look_soon(self) -> None:
        """A look that waits already will see these files too: one put off at each change would never come while a build writes."""
        if self._closed or self._is_waiting.is_set():
            return
        self._is_waiting.set()
        self._later = threading.Timer(_SETTLE_SECONDS, self._look_now)
        self._later.daemon = True
        self._later.start()

    def _look_now(self) -> None:
        self._is_waiting.clear()
        self.look()

    def _use_a_folder_of_the_build(self) -> None:
        """The build folder in use may be of a build system that went, or that is not the project's own any more."""
        name = with_folders(self._core)
        system = next((each for each in self._core.workspace.build_systems if each.name == name), None)
        folders = [] if system is None else system.folders()
        self._core.post(lambda: self._use_one_of(folders))

    def _use_one_of(self, folders: list[BuildFolder]) -> None:
        active = self._core.workspace.active_build
        if active is None and folders or active is not None and active.path not in {folder.path for folder in folders}:
            self._core.workspace.set_active_build(folders[0] if folders else None)

    def _tell(self) -> None:
        for changed in list(self._observers):
            try:
                changed()
            except Exception:
                _LOGGER.exception("an observer of the plugins failed")
