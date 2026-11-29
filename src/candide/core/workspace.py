import os
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import watchfiles

_SKIPPED = {".git", "__pycache__", ".venv"}


@dataclass(frozen=True)
class BuildFolder:
    path: pathlib.Path
    name: str
    compile_commands: pathlib.Path | None
    python_paths: list[pathlib.Path]


class BuildSystem(Protocol):
    name: str

    def folders(self) -> list[BuildFolder]: ...


def _skipped(folder: pathlib.Path) -> bool:
    return folder.name in _SKIPPED or (folder / "meson-info").is_dir()


def _tree(root: pathlib.Path) -> list[str]:
    found = []
    for directory, folders, names in os.walk(root):
        base = pathlib.Path(directory)
        folders[:] = [name for name in folders if not _skipped(base / name)]
        found.extend((base / name).relative_to(root).as_posix() for name in names)
    return sorted(found)


class Workspace:
    def __init__(self, root: pathlib.Path):
        self.root = pathlib.Path(root)
        self.build_systems: list[BuildSystem] = []
        self.active_build: BuildFolder | None = None
        self._observers: list[Callable[[set[str]], None]] = []
        self._build_observers: list[Callable[[BuildFolder | None], None]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def files(self) -> list[str]:
        return _tree(self.root)

    def watch(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._watch, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def observe(self, callback: Callable[[set[str]], None]) -> None:
        self._observers.append(callback)

    def set_active_build(self, folder: BuildFolder | None) -> None:
        self.active_build = folder
        for callback in list(self._build_observers):
            callback(folder)

    def observe_build(self, callback: Callable[[BuildFolder | None], None]) -> None:
        self._build_observers.append(callback)

    def _watch(self) -> None:
        for changes in watchfiles.watch(self.root, stop_event=self._stop):
            paths = {
                pathlib.Path(path).relative_to(self.root).as_posix()
                for _, path in changes
            }
            for callback in list(self._observers):
                callback(paths)
