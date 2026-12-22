"""The folders the user trusts: opening one lets git (which runs programs a repository's own config
names) work in it. Kept in the user's settings, never in the folder, which could ship its own
answer. Folders that came from elsewhere (a clone) are kept beside them: each needs its own answer,
even inside a trusted folder."""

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
        self._asked_file = self.file.with_name("ask.json")

    def trusts(self, folder: pathlib.Path) -> bool:
        """`folder` or a folder holding it was trusted, and nothing nearer to it is to be asked about."""
        resolved = pathlib.Path(folder).resolve()
        trusted = _nearest(resolved, _read(self.file))
        return trusted > 0 and trusted >= _nearest(resolved, _read(self._asked_file))

    def trust(self, folder: pathlib.Path) -> None:
        _add(self.file, folder)

    def ask_about(self, folder: pathlib.Path) -> None:
        """Trusting a folder that holds `folder` does not trust it: only `trust(folder)` does."""
        _add(self._asked_file, folder)


def _nearest(folder: pathlib.Path, listed: list[pathlib.Path]) -> int:
    """How deep the deepest listed folder holding `folder` (or itself) is; 0 for none."""
    return max((len(path.parts) for path in listed if folder.is_relative_to(path)), default=0)


def _add(file: pathlib.Path, folder: pathlib.Path) -> None:
    folders = {str(path) for path in _read(file)} | {str(pathlib.Path(folder).resolve())}
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(sorted(folders), indent=1), encoding="utf-8")


def _read(file: pathlib.Path) -> list[pathlib.Path]:
    try:
        folders = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [pathlib.Path(path) for path in folders if isinstance(path, str)] if isinstance(folders, list) else []
