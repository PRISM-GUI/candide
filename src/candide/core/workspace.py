import logging
import os
import pathlib
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple, Protocol

import watchfiles

from candide.core.python_choice import chosen, python_in

_LOGGER = logging.getLogger(__name__)
_SKIPPED = {".git", "__pycache__", ".venv", ".candide", "node_modules"}
_VENV_PYTHONS = ("bin/python", "Scripts/python.exe")
_PACKAGE_FOLDERS = {"site-packages", "dist-packages"}


def is_library(root: pathlib.Path, path: str) -> bool:
    """Whether `path` (relative to `root`, or absolute) is somebody else's code: outside the
    root, in a virtualenv folder (found by its pyvenv.cfg) or in a site-packages folder."""
    try:
        relative = (root / path).resolve().relative_to(root)
    except ValueError:
        return True
    if _PACKAGE_FOLDERS & set(relative.parts):
        return True
    folders = (root.joinpath(*relative.parts[:depth]) for depth in range(1, len(relative.parts)))
    return any((folder / "pyvenv.cfg").is_file() for folder in folders)


_VENDORED = {
    "subprojects", "third_party", "third-party", "thirdparty", "3rdparty", "vendor", "vendored", "extern", "externals",
    "node_modules", *_PACKAGE_FOLDERS,
}


def is_vendored(path: str) -> bool:
    """Whether `path`, relative to the project, is somebody else's code kept in it, by the usual names of such folders."""
    return not _VENDORED.isdisjoint(path.lower().split("/")[:-1])


def worktree_owner(root: pathlib.Path) -> pathlib.Path | None:
    """The project an agent's worktree was made from; None when `root` is not in one."""
    for folder in root.parents:
        if folder.name == "worktrees" and folder.parent.name == ".candide":
            return folder.parent.parent
    return None


def project_python(root: pathlib.Path) -> pathlib.Path:
    """The Python of the environment the user picked for `root`, else of the virtualenv directly in it (any
    name, found by its pyvenv.cfg; `.venv` first), else of the project `root` is a worktree of, else the one Candide runs on."""
    return environment_python(root) or pathlib.Path(sys.executable)


def environment_python(root: pathlib.Path) -> pathlib.Path | None:
    """The same, None when the project has no environment."""
    picked = chosen(root)
    owner = worktree_owner(root)
    return (python_in(picked) if picked else None) or _venv_python(root) or (environment_python(owner) if owner else None)


def _venv_python(root: pathlib.Path) -> pathlib.Path | None:
    folders = sorted(
        (folder for folder in root.iterdir() if (folder / "pyvenv.cfg").is_file()),
        key=lambda folder: (folder.name != ".venv", folder.name),
    )
    pythons = (folder / relative for folder in folders for relative in _VENV_PYTHONS)
    return next((python for python in pythons if python.is_file()), None)


@dataclass(frozen=True)
class BuildFolder:
    path: pathlib.Path
    name: str
    compile_commands: pathlib.Path | None
    python_paths: list[pathlib.Path]


@dataclass(frozen=True)
class CompileCommands:
    """How the C++ files are compiled, by a build system that has no folders to choose from: an Arduino sketch's."""

    folder: pathlib.Path  # of its compile_commands.json
    compilers: tuple[str, ...]  # clangd may ask these where their headers are


class BuildSystem(Protocol):
    name: str

    def folders(self) -> list[BuildFolder]: ...


def names_a_project_file(path: str) -> bool:
    """Whether a stored path stays inside the project by its text alone. The disk is not touched:
    on Windows, looking at `\\\\server\\share` already sends the user's credentials there."""
    windows = pathlib.PureWindowsPath(path)
    return bool(path) and not windows.anchor and ".." not in windows.parts and "\0" not in path


def is_network_path(path: str) -> bool:
    """Whether `path` names another computer or a device of Windows, by its text alone: see names_a_project_file.
    To ask before the disk is, of any path a program, a page or the clipboard gives."""
    return path.replace("\\", "/").startswith(("//", "/??/"))


# In a folder nobody looks into: a Meson build folder, a CMake one, a virtualenv, whatever their names, and
# a cache as pytest, ruff and cargo mark theirs.
_MARKS = ("meson-info", "CMakeCache.txt", "pyvenv.cfg", "CACHEDIR.TAG")
_CMAKE_SOURCES = "CMakeLists.txt"  # beside its cache: sources built in place, which stay in the project


class _Kept:
    """The watcher's filter: a build writes thousands of files, each folder is looked at once."""

    _SECONDS = 2.0  # a folder may become a build folder

    def __init__(self, root: pathlib.Path):
        self._root = root
        self._known: dict[str, bool] = {}
        self._since = time.monotonic()

    def __call__(self, _change: object, path: str) -> bool:
        if time.monotonic() - self._since > self._SECONDS:
            self._known, self._since = {}, time.monotonic()
        folder, name = os.path.split(path)
        if name in _MARKS:  # the folder's files leave the project now: news to the folder above
            folder = os.path.dirname(folder)
        if folder not in self._known:
            self._known[folder] = self._keeps(pathlib.Path(folder).resolve())
        return self._known[folder] and name not in _SKIPPED and (name in _MARKS or not _marked(path))

    def _keeps(self, folder: pathlib.Path) -> bool:
        if folder == self._root:
            return True
        if not folder.is_relative_to(self._root):
            return False
        key = str(folder)
        if key not in self._known:
            self._known[key] = folder.name not in _SKIPPED and not _marked(key) and self._keeps(folder.parent)
        return self._known[key]


def _marked(folder: str) -> bool:
    return os.path.isdir(folder) and _is_skipped(lambda name: os.path.exists(os.path.join(folder, name)))


def _is_skipped(has: Callable[[str], bool]) -> bool:
    """Whether a folder that `has` these names is one nobody looks into."""
    return any(has(mark) for mark in _MARKS if mark != "CMakeCache.txt" or not has(_CMAKE_SOURCES))


class _Listing(NamedTuple):
    files: list[str]
    folders: list[str]  # those with no file too, not the project's own


def _walk(root: pathlib.Path) -> _Listing:
    files, kept = [], []
    top = str(root)
    for directory, folders, names in os.walk(top):
        if directory != top and _is_skipped({*names, *folders}.__contains__):
            folders.clear()
            continue
        folders[:] = [name for name in folders if name not in _SKIPPED]
        base = pathlib.PurePath(directory[len(top) :].lstrip(os.sep)).as_posix() if directory != top else ""
        if base:
            kept.append(base)
        files.extend(f"{base}/{name}" if base else name for name in names)
    return _Listing(sorted(files), sorted(kept))


class Workspace:
    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root).resolve()
        self.build_systems: list[BuildSystem] = []
        self.active_build: BuildFolder | None = None
        self._observers: list[Callable[[set[str]], None]] = []
        self._build_observers: list[Callable[[BuildFolder | None], None]] = []
        self._model_observers: list[Callable[[], None]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._listed: _Listing | None = None  # while watching: the last walk, until a change

    def files(self) -> list[str]:
        return list(self._listing().files)

    def folders(self) -> list[str]:
        """Every folder below the project's own, whether it holds a file or not."""
        return list(self._listing().folders)

    def _listing(self) -> _Listing:
        if self._thread is None:
            return _walk(self.root)  # nothing would say it is stale
        listed = self._listed
        if listed is None:
            listed = self._listed = _walk(self.root)
        return listed

    def watch(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
            self._listed = None

    def observe(self, callback: Callable[[set[str]], None]) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def set_active_build(self, folder: BuildFolder | None) -> None:
        self.active_build = folder
        for callback in list(self._build_observers):
            callback(folder)
        self.tell_model()

    def tell_model(self) -> None:
        """What the active build folder has changed (targets, tests, results), or it is another one."""
        for callback in list(self._model_observers):
            callback()

    def observe_model(self, callback: Callable[[], None]) -> Callable[[], None]:
        self._model_observers.append(callback)
        return lambda: self._model_observers.remove(callback) if callback in self._model_observers else None

    def observe_build(
        self, callback: Callable[[BuildFolder | None], None]
    ) -> Callable[[], None]:
        self._build_observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._build_observers:
                self._build_observers.remove(callback)

        return unsubscribe

    def _changed_before_watching(self) -> set[str]:
        """What came or went between the first list and the moment the watching began."""
        listed = self._listed
        if listed is None:
            return set()
        now = _walk(self.root)
        return (set(listed.files) ^ set(now.files)) | (set(listed.folders) ^ set(now.folders))

    def _watch(self) -> None:
        changes = watchfiles.watch(
            self.root,
            watch_filter=_Kept(self.root),
            stop_event=self._stop,
            rust_timeout=1000,
            yield_on_timeout=True,
        )
        missed = self._changed_before_watching
        for batch in changes:
            paths = {
                pathlib.Path(path).relative_to(self.root).as_posix()
                for _, path in batch
            } | missed()
            missed = set
            if not paths:
                continue
            self._listed = _walk(self.root)  # here: those told, the window first, must not walk the project
            for callback in list(self._observers):
                try:
                    callback(paths)
                except Exception:
                    _LOGGER.exception("workspace observer failed")
