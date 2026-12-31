"""The texts of files that have edits not saved, for a Candide that is killed: kept on this computer beside Candide's
other state, which only its user can read, and never in the project. One file for each, rewritten as it changes."""

from __future__ import annotations

import hashlib
import json
import logging
import pathlib
from typing import NamedTuple

from candide.core.files import read_regular, when_not_read, write_bytes_atomic
from candide.core.registry import beside
from candide.core.workspace import names_a_project_file

_LOGGER = logging.getLogger(__name__)
_SUFFIX = ".unsaved"
_OPENING = "opening"
_MOST_BYTES = 50_000_000  # of a file


class Kept(NamedTuple):
    path: str
    data: bytes  # the text with its edits; a whole file of a notebook
    base: str  # what the file on the disk was when they began: `digest_of`


def digest_of(file: pathlib.Path) -> str:
    """Empty for a file that is not there."""
    try:
        return digest_of_data(file.read_bytes())
    except OSError:
        return ""


def digest_of_data(data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


class UnsavedTexts:
    """Any thread, one at a time for a file."""

    def __init__(self, project: pathlib.Path):
        self._folder = beside(project, _SUFFIX)

    def keep(self, kept: Kept) -> None:
        """OSError when it cannot be written. One too large is not kept, nor its older text, which would come back as if it were it."""
        if len(kept.data) > _MOST_BYTES:
            self.forget(kept.path)
            return
        self._folder.mkdir(mode=0o700, exist_ok=True)
        write_bytes_atomic(self._file(kept.path), _written(kept), 0o600)

    def forget(self, path: str) -> None:
        when_not_read(lambda: self._file(path).unlink(missing_ok=True))

    def all(self) -> list[Kept]:
        found = [_read(file) for file in sorted(self._folder.glob("*.text"))]
        return sorted(kept for kept in found if kept is not None)

    def opening(self) -> bool:
        """Said before the files of last time are opened, until `opened`. Whether that never came the last time: one of
        them may be what ends Candide."""
        mark = self._folder / _OPENING
        failed = mark.exists()
        self._folder.mkdir(mode=0o700, exist_ok=True)
        mark.touch()
        return failed

    def opened(self) -> None:
        (self._folder / _OPENING).unlink(missing_ok=True)

    def _file(self, path: str) -> pathlib.Path:
        return self._folder / f"{hashlib.sha256(path.encode('utf-8', 'surrogateescape')).hexdigest()[:32]}.text"


def _written(kept: Kept) -> bytes:
    return json.dumps({"path": kept.path, "base": kept.base}).encode() + b"\n" + kept.data


def _read(file: pathlib.Path) -> Kept | None:
    try:
        about, _line, data = read_regular(file, 2 * _MOST_BYTES, allow_symlink=False).partition(b"\n")
        said = json.loads(about)
        path, base = said["path"], said["base"]
        if not names_a_project_file(path) or not isinstance(base, str):
            raise ValueError("not of a file of a project")
    except (OSError, ValueError, KeyError, TypeError) as error:
        _LOGGER.warning("%s has no edits to bring back: %s", file, error)
        return None
    return Kept(path, data, base)
