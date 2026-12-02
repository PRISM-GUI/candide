"""The folders the user trusts: opening one lets git (which runs programs a repository's own config
names) work in it. Kept in the user's settings, never in the folder, which could ship its own
answer."""

from __future__ import annotations

import json
import os
import pathlib
import sys


def user_settings() -> pathlib.Path:
    if folder := os.environ.get("CANDIDE_CONFIG_DIR"):
        return pathlib.Path(folder)
    if sys.platform == "darwin":
        return pathlib.Path.home() / "Library" / "Application Support" / "candide"
    if os.name == "nt":
        return pathlib.Path(os.environ.get("APPDATA") or pathlib.Path.home()) / "candide"
    return pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config") / "candide"


class Trust:
    def __init__(self, file: pathlib.Path | None = None):
        self.file = file or user_settings() / "trusted.json"

    def trusts(self, folder: pathlib.Path) -> bool:
        """`folder` or a folder holding it was trusted."""
        resolved = pathlib.Path(folder).resolve()
        return any(resolved.is_relative_to(trusted) for trusted in self._folders())

    def trust(self, folder: pathlib.Path) -> None:
        folders = {str(path) for path in self._folders()} | {str(pathlib.Path(folder).resolve())}
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(sorted(folders), indent=1), encoding="utf-8")

    def _folders(self) -> list[pathlib.Path]:
        try:
            folders = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [pathlib.Path(path) for path in folders if isinstance(path, str)] if isinstance(folders, list) else []
