"""The folders the user trusts: opening one lets git (which runs programs a repository's own config
names) work in it. Kept in the user's settings, never in the folder, which could ship its own
answer. Folders that came from elsewhere (a clone) are kept beside them: each needs its own answer,
even inside a trusted folder."""

from __future__ import annotations

import json
import os
import pathlib
import sys
import threading
from collections.abc import Callable

from candide.core.files import write_atomic

_ANSWERING = threading.Lock()  # around reading the folders and writing them with one more or less


def user_settings() -> pathlib.Path:
    if folder := os.environ.get("CANDIDE_CONFIG_DIR"):
        return pathlib.Path(folder)
    if sys.platform == "darwin":
        return pathlib.Path.home() / "Library" / "Application Support" / "candide"
    if os.name == "nt":
        return pathlib.Path(os.environ.get("APPDATA") or pathlib.Path.home()) / "candide"
    return pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config") / "candide"


def user_state() -> pathlib.Path:
    """What says how things are now, which nobody backs up or copies to another machine."""
    if folder := os.environ.get("CANDIDE_CONFIG_DIR"):
        return pathlib.Path(folder) / "state"
    if sys.platform == "darwin":
        return user_settings()
    if os.name == "nt":
        return pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home()) / "candide"
    return pathlib.Path(os.environ.get("XDG_STATE_HOME") or pathlib.Path.home() / ".local" / "state") / "candide"


class Trust:
    def __init__(self, file: pathlib.Path | None = None):
        self.file = file or user_settings() / "trusted.json"
        self._asked_file = self.file.with_name("ask.json")

    def trusts(self, folder: pathlib.Path) -> bool:
        """`folder` or a folder holding it was trusted, and nothing nearer to it is to be asked about."""
        resolved = pathlib.Path(folder).resolve()
        try:
            asked = _nearest(resolved, _read(self._asked_file))
        except ValueError:
            return False
        trusted = _nearest(resolved, self._trusted())
        return trusted > 0 and trusted >= asked

    def needs_its_own(self, root: pathlib.Path) -> Callable[[str], bool]:
        """Whether a folder, by its path from `root`, is to be asked about though `root` is trusted: a clone put there. All are when that cannot be read."""
        top = pathlib.Path(root).resolve()
        try:
            asked = [path for path in _read(self._asked_file) if path != top and path.is_relative_to(top)]
        except ValueError:
            return lambda folder: folder != ""
        trusted = self._trusted() if asked else []
        return lambda folder: _nearest(top / folder, asked) > _nearest(top / folder, trusted)

    def trust(self, folder: pathlib.Path) -> None:
        with _ANSWERING:
            _write(self.file, [*self._trusted(), pathlib.Path(folder).resolve()])

    def ask_about(self, folder: pathlib.Path) -> None:
        """What is about to be in `folder` comes from elsewhere: only a new `trust(folder)` trusts it,
        not an older one, nor that of a folder holding it. ValueError when that cannot be kept."""
        new = pathlib.Path(folder).resolve()
        with _ANSWERING:
            _write(self._asked_file, [*_read(self._asked_file), new])
            trusted = self._trusted()
            kept = [path for path in trusted if not path.is_relative_to(new)]
            if kept != trusted:
                _write(self.file, kept)

    def asks_about(self, folder: pathlib.Path) -> bool:
        return pathlib.Path(folder).resolve() in _read(self._asked_file)

    def nothing_came(self, folder: pathlib.Path) -> None:
        """Takes `ask_about(folder)` back: what was to be put there was not."""
        gone = pathlib.Path(folder).resolve()
        with _ANSWERING:
            _write(self._asked_file, [path for path in _read(self._asked_file) if path != gone])

    def distrust(self, folder: pathlib.Path) -> None:
        """Neither `folder` nor what is in it: a folder there needs an answer of its own."""
        if self.trusts(folder):
            self.ask_about(folder)

    def _trusted(self) -> list[pathlib.Path]:
        try:
            return _read(self.file)
        except ValueError:
            return []


def _nearest(folder: pathlib.Path, listed: list[pathlib.Path]) -> int:
    """How deep the deepest listed folder holding `folder` (or itself) is; 0 for none."""
    return max((len(path.parts) for path in listed if folder.is_relative_to(path)), default=0)


def _write(file: pathlib.Path, folders: list[pathlib.Path]) -> None:
    # simplify: no lock between two Candides, which can lose one of two answers given in the same instant.
    # A lock file when more than a click writes here.
    file.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(file, json.dumps(sorted({str(path) for path in folders}), indent=1))


def _read(file: pathlib.Path) -> list[pathlib.Path]:
    """No file: no folders. ValueError for one that cannot be read or is not a list of folders."""
    try:
        folders = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except OSError as error:
        raise ValueError(f"cannot read {file}: {error}") from error
    if not isinstance(folders, list) or not all(isinstance(path, str) for path in folders):
        raise ValueError(f"{file} is not a list of folders")
    return [pathlib.Path(path) for path in folders]
