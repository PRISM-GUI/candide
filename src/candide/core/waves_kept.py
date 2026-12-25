"""The signals the user chose to see of each test bench's waves, in their order, and how their values are written: kept in the
project's `.candide` folder."""

from __future__ import annotations

import json
import pathlib
from collections.abc import Iterable

from candide.core.files import read_json, write_atomic
from candide.core.vcd import Waves
from candide.core.waves_view import RADICES, Row

_KEPT_BENCHES = 100
_KEPT_ROWS = 1000  # of one
_MAX_BYTES = 4_000_000


class WavesKept:
    def __init__(self, folder: pathlib.Path | None):
        """`folder`: None keeps nothing on disk."""
        self._file = folder / "waves.json" if folder is not None else None
        stored = read_json(self._file, _MAX_BYTES, allow_symlink=False) if self._file else None
        self._benches = _checked(stored)

    def rows(self, bench: str, waves: Waves) -> tuple[Row, ...]:
        """Those chosen that are still among the signals; none when nothing was."""
        now = {signal.path: signal for signal in waves.signals}
        return tuple(Row(now[path], radix) for path, radix in self._benches.get(bench, ()) if path in now)

    def note(self, bench: str, rows: Iterable[Row]) -> None:
        """The bench last noted is the last one forgotten. No row left is no choice: the first signals show again."""
        self._benches.pop(bench, None)
        if chosen := [(row.signal.path, row.radix) for row in rows][:_KEPT_ROWS]:
            self._benches[bench] = chosen

    def text(self) -> str:
        """For `write`, on any thread."""
        return json.dumps(dict(list(self._benches.items())[-_KEPT_BENCHES:]))

    def write(self, text: str) -> None:
        if self._file is not None:
            write_atomic(self._file, text)


def _checked(stored: object) -> dict[str, list[tuple[str, str]]]:
    """A cloned project could ship its own."""
    benches = stored.items() if isinstance(stored, dict) else ()
    return {bench: _rows(rows) for bench, rows in benches if isinstance(rows, list)}


def _rows(rows: list) -> list[tuple[str, str]]:
    return [(row[0], row[1]) for row in rows[:_KEPT_ROWS] if _is_row(row)]


def _is_row(row: object) -> bool:
    return isinstance(row, list) and len(row) == 2 and isinstance(row[0], str) and isinstance(row[1], str) and row[1] in RADICES
