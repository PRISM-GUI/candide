import logging
import os
import pathlib
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import watchfiles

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


def worktree_owner(root: pathlib.Path) -> pathlib.Path | None:
    """The project an agent's worktree was made from; None when `root` is not in one."""
    for folder in root.parents:
        if folder.name == "worktrees" and folder.parent.name == ".candide":
            return folder.parent.parent
    return None


def project_python(root: pathlib.Path) -> pathlib.Path:
    """The Python of the virtualenv directly in `root` (any name, found by its pyvenv.cfg; `.venv`
    first), else of the project `root` is a worktree of, else the one Candide runs on."""
    owner = worktree_owner(root)
    found = _venv_python(root) or (_venv_python(owner) if owner else None)
    return found or pathlib.Path(sys.executable)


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


class BuildSystem(Protocol):
    name: str

    def folders(self) -> list[BuildFolder]: ...


def names_a_project_file(path: str) -> bool:
    """Whether a stored path stays inside the project by its text alone. The disk is not touched:
    on Windows, looking at `\\\\server\\share` already sends the user's credentials there."""
    windows = pathlib.PureWindowsPath(path)
    return bool(path) and not windows.anchor and ".." not in windows.parts and "\0" not in path


def _skipped(folder: pathlib.Path) -> bool:
    return (
        folder.name in _SKIPPED
        or (folder / "meson-info").is_dir()  # a Meson build folder, whatever its name
        or (folder / "pyvenv.cfg").is_file()  # a virtualenv, whatever its name
        or (folder / "CACHEDIR.TAG").is_file()  # a cache, as pytest, ruff and cargo mark theirs
    )


def _ignored(root: pathlib.Path, path: str) -> bool:
    try:
        relative = pathlib.Path(path).resolve().relative_to(root)
    except ValueError:
        return True
    directory = root
    for part in relative.parts:
        directory = directory / part
        if _skipped(directory):
            return True
    return False


def _tree(root: pathlib.Path) -> list[str]:
    found = []
    for directory, folders, names in os.walk(root):
        base = pathlib.Path(directory)
        folders[:] = [name for name in folders if not _skipped(base / name)]
        found.extend((base / name).relative_to(root).as_posix() for name in names)
    return sorted(found)


class Workspace:
    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root).resolve()
        self.build_systems: list[BuildSystem] = []
        self.active_build: BuildFolder | None = None
        self._observers: list[Callable[[set[str]], None]] = []
        self._build_observers: list[Callable[[BuildFolder | None], None]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._files: list[str] | None = None  # while watching: the last walk, until a change

    def files(self) -> list[str]:
        if self._thread is None:
            return _tree(self.root)  # nothing would say it is stale
        files = self._files
        if files is None:
            files = self._files = _tree(self.root)
        return list(files)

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
            self._files = None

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

    def observe_build(
        self, callback: Callable[[BuildFolder | None], None]
    ) -> Callable[[], None]:
        self._build_observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._build_observers:
                self._build_observers.remove(callback)

        return unsubscribe

    def _watch(self) -> None:
        changes = watchfiles.watch(
            self.root,
            watch_filter=lambda _, path: not _ignored(self.root, path),
            stop_event=self._stop,
        )
        for batch in changes:
            paths = {
                pathlib.Path(path).relative_to(self.root).as_posix()
                for _, path in batch
            }
            self._files = None
            for callback in list(self._observers):
                try:
                    callback(paths)
                except Exception:
                    _LOGGER.exception("workspace observer failed")
