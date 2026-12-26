"""Small things the user keeps under a name, in a file of JSON: commands, snippets."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Callable, Mapping
from dataclasses import asdict

from candide.core.files import read_json, write_atomic

_MOST = 500
_MOST_BYTES = 1 << 20


class KeptByName[T]:
    """In `file`, or while Candide runs only; in the order they were made. `read` makes one of a dictionary: None when it is
    not one."""

    def __init__(self, file: pathlib.Path | None, read: Callable[[dict], T | None]):
        self._file, self._read = file, read
        self._kept: dict[str, T] = {}
        self.reload()

    def reload(self) -> None:
        """Another Candide may have changed the file."""
        if self._file is None:
            return
        stored = read_json(self._file, _MOST_BYTES, allow_symlink=False)
        entries = stored.items() if isinstance(stored, dict) else ()
        read = {name: self._read(entry) for name, entry in entries if name and isinstance(entry, dict)}
        self._kept = {name: entry for name, entry in read.items() if entry is not None}

    def all(self) -> dict[str, T]:
        return dict(self._kept)

    def keep(self, name: str, entry: T, instead_of: str | None = None) -> None:
        """`instead_of`: what it was called; it keeps its place."""
        self.reload()
        if instead_of is None or instead_of not in self._kept:
            self._write({**self._kept, name: entry})
            return
        others = [(kept, each) for kept, each in self._kept.items() if kept != name or kept == instead_of]
        self._write(dict((name, entry) if kept == instead_of else (kept, each) for kept, each in others))

    def forget(self, name: str) -> None:
        self.reload()
        self._write({kept: entry for kept, entry in self._kept.items() if kept != name})

    def _write(self, kept: Mapping[str, T]) -> None:
        self._kept = dict(list(kept.items())[-_MOST:])
        if self._file is not None:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(self._file, json.dumps({name: asdict(entry) for name, entry in self._kept.items()}, indent=1, ensure_ascii=False))
