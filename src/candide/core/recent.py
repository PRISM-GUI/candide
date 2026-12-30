"""The folders Candide opened last, newest first, for the start window. Kept in the user's
settings, next to the trusted folders."""

from __future__ import annotations

import os
import pathlib

from candide.core.files import read_json, write_json
from candide.core.trust import user_settings
from candide.core.workspace import is_library, names_a_project_file

KEPT = 10
KEPT_FILES = 30
_MAX_BYTES = 64 * 1024


class RecentFolders:
    def __init__(self, file: pathlib.Path | None = None):
        self.file = file or user_settings() / "recent.json"

    def folders(self) -> list[pathlib.Path]:
        """The ones that still exist."""
        return [folder for folder in self._stored() if folder.is_dir()]

    def usual_parent(self) -> pathlib.Path:
        """Where another project would go: beside the one opened last, else in the home folder."""
        parent = next((folder.parent for folder in self.folders()), None)
        return parent if parent is not None and os.access(parent, os.W_OK) else pathlib.Path.home()

    def add(self, folder: pathlib.Path) -> None:
        opened = pathlib.Path(folder).resolve()
        kept = [opened, *(f for f in self._stored() if f != opened)][:KEPT]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.file, [str(f) for f in kept])

    def _stored(self) -> list[pathlib.Path]:
        stored = read_json(self.file, _MAX_BYTES)
        return [pathlib.Path(path) for path in stored if isinstance(path, str)] if isinstance(stored, list) else []


class RecentFiles:
    """The project's files opened last, newest first, kept in its `.candide` folder (None: only
    while Candide runs)."""

    def __init__(self, root: pathlib.Path, folder: pathlib.Path | None):
        self._root = root
        self._file = folder / "recent_files.kept" if folder is not None else None
        stored = read_json(self._file, _MAX_BYTES, allow_symlink=False) if self._file else None
        paths = [path for path in stored if isinstance(path, str)] if isinstance(stored, list) else []
        self._paths = [path for path in paths[:KEPT_FILES] if self._is_ours(path)]

    def paths(self) -> list[str]:
        return [path for path in self._paths if (self._root / path).is_file()]

    def paths_kept(self) -> list[str]:
        """Also those not on the disk now."""
        return list(self._paths)

    def add(self, path: str) -> None:
        self._keep([path, *(p for p in self._paths if p != path)])

    def move(self, old: str, new: str) -> None:
        if old != new and old in self._paths:
            self._keep([new if path == old else path for path in self._paths if path != new])

    def _keep(self, paths: list[str]) -> None:
        self._paths = paths[:KEPT_FILES]
        if self._file is not None:
            write_json(self._file, self._paths)

    def _is_ours(self, path: str) -> bool:
        """A cloned project could ship its own list, naming files elsewhere."""
        return names_a_project_file(path) and not is_library(self._root, path)
