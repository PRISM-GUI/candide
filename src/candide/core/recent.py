"""The folders Candide opened last, newest first, for the start window. Kept in the user's
settings, next to the trusted folders."""

from __future__ import annotations

import json
import pathlib

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_settings

KEPT = 10
_MAX_BYTES = 64 * 1024


class RecentFolders:
    def __init__(self, file: pathlib.Path | None = None):
        self.file = file or user_settings() / "recent.json"

    def folders(self) -> list[pathlib.Path]:
        """The ones that still exist."""
        return [folder for folder in self._stored() if folder.is_dir()]

    def add(self, folder: pathlib.Path) -> None:
        opened = pathlib.Path(folder).resolve()
        kept = [opened, *(f for f in self._stored() if f != opened)][:KEPT]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.file, json.dumps([str(f) for f in kept], indent=1))

    def _stored(self) -> list[pathlib.Path]:
        stored = read_json(self.file, _MAX_BYTES)
        return [pathlib.Path(path) for path in stored if isinstance(path, str)] if isinstance(stored, list) else []
