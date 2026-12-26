"""What the parts of the project's scripts gave the last time they ran, for when a script is opened again: kept on this computer beside
Candide's other state, which only its user can read, and never in the project. No window here."""

from __future__ import annotations

import hashlib
import json
import logging
import pathlib
from collections.abc import Sequence
from typing import NamedTuple

from candide.core.files import read_json, write_bytes_atomic
from candide.core.registry import beside
from candide.core.script_cells import Piece

_LOGGER = logging.getLogger(__name__)
_SUFFIX = ".results"
_MOST_BYTES = 20_000_000  # of a script
_MOST_SCRIPTS = 50


class KeptRun(NamedTuple):
    piece: Piece  # as it was when it ran
    cell: dict  # of a notebook: its code, its number, what it gave


class KeptResults:
    def __init__(self, project: pathlib.Path):
        self._folder = beside(project, _SUFFIX)

    def keep(self, path: str, runs: Sequence[KeptRun], shown: bool = True) -> None:
        """Instead of those kept before. `shown`: they were in sight. The largest ones are left out when they are too much together."""
        written = [json.dumps({"piece": run.piece._asdict(), "cell": run.cell}) for run in runs]
        while sum(map(len, written)) > _MOST_BYTES:
            written.remove(max(written, key=len))
        if not written:
            self.forget(path)
            return
        try:
            self._folder.mkdir(mode=0o700, exist_ok=True)
            write_bytes_atomic(self._file(path), f'{{"shown": {json.dumps(shown)}, "runs": [{",".join(written)}]}}'.encode(), 0o600)
            self._forget_oldest()
        except OSError as error:
            _LOGGER.warning("the results of %s are not kept: %s", path, error)

    def of(self, path: str) -> tuple[list[KeptRun], bool]:
        """And whether they were in sight."""
        stored = read_json(self._file(path), 2 * _MOST_BYTES, allow_symlink=False)
        runs = stored.get("runs") if isinstance(stored, dict) else None
        found = [run for each in (runs if isinstance(runs, list) else []) if (run := _read(each)) is not None]
        return found, bool(found) and stored.get("shown") is True

    def forget(self, path: str) -> None:
        self._file(path).unlink(missing_ok=True)

    def _forget_oldest(self) -> None:
        files = sorted(self._folder.glob("*.json"), key=lambda file: file.stat().st_mtime, reverse=True)
        for file in files[_MOST_SCRIPTS:]:
            file.unlink(missing_ok=True)

    def _file(self, path: str) -> pathlib.Path:
        return self._folder / f"{hashlib.sha256(path.encode('utf-8', 'surrogateescape')).hexdigest()[:32]}.json"


def _read(stored: object) -> KeptRun | None:
    try:
        said, cell = stored["piece"], stored["cell"]
        piece = Piece(str(said["title"]), int(said["first"]), int(said["last"]), str(said["text"]))
        return KeptRun(piece, cell) if cell["cell_type"] == "code" and isinstance(cell["outputs"], list) else None
    except (KeyError, TypeError, ValueError):
        return None
