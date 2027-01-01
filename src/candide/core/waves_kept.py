"""The signals the user chose to see of each test bench's waves, in their order, and how their values are written: kept in the
project's `.candide` folder."""

from __future__ import annotations

import json
import pathlib
import re
from collections.abc import Iterable

from candide.core.files import read_json, write_atomic
from candide.core.vcd import Waves
from candide.core.waves_view import CURVE_HEIGHTS, RADICES, Row

_KEPT_BENCHES = 100
_KEPT_ROWS = 1000  # of one
_MAX_BYTES = 4_000_000
_COLOR = re.compile("#[0-9a-fA-F]{6}")
_Kept = tuple[str, str, bool, str, int]  # a signal's path, then the look of its row


class WavesKept:
    def __init__(self, folder: pathlib.Path | None):
        """`folder`: None keeps nothing on disk."""
        self._file = folder / "waves.kept" if folder is not None else None
        stored = read_json(self._file, _MAX_BYTES, allow_symlink=False) if self._file else None
        self._benches = _checked(stored)

    def rows(self, bench: str, waves: Waves) -> tuple[Row, ...]:
        """Those chosen that are still among the signals; none when nothing was."""
        now = {signal.path: signal for signal in waves.signals}
        return tuple(Row(now[path], *look) for path, *look in self._benches.get(bench, ()) if path in now)

    def note(self, bench: str, rows: Iterable[Row]) -> None:
        """The bench last noted is the last one forgotten. No row left is no choice: the first signals show again."""
        self._benches.pop(bench, None)
        if chosen := [(row.signal.path, row.radix, row.curve, row.color, row.tall) for row in rows][:_KEPT_ROWS]:
            self._benches[bench] = chosen

    def text(self) -> str:
        """For `write`, on any thread."""
        return json.dumps(dict(list(self._benches.items())[-_KEPT_BENCHES:]))

    def write(self, text: str) -> None:
        if self._file is not None:
            write_atomic(self._file, text)


def _checked(stored: object) -> dict[str, list[_Kept]]:
    """A cloned project could ship its own."""
    benches = stored.items() if isinstance(stored, dict) else ()
    return {bench: _rows(rows) for bench, rows in benches if isinstance(rows, list)}


def _rows(rows: list) -> list[_Kept]:
    return [found for row in rows[:_KEPT_ROWS] if (found := _row(row)) is not None]


def _row(row: object) -> _Kept | None:
    """Its path and its radix, and what later versions added: a curve or not, a colour, the height of a curve."""
    if not isinstance(row, list) or len(row) not in (2, 4, 5):
        return None
    path, radix, curve, color, tall = (*row, *(False, "", CURVE_HEIGHTS[0])[len(row) - 2:])
    known = isinstance(path, str) and radix in RADICES and isinstance(curve, bool) and isinstance(color, str)
    return (path, radix, curve, color if _COLOR.fullmatch(color) else "", next((each for each in CURVE_HEIGHTS if each == tall), CURVE_HEIGHTS[0])) if known else None
