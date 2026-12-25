"""The placed design of an FPGA project's last build, read when asked and again only when a build made another."""

from __future__ import annotations

import pathlib
import threading
from collections.abc import Callable, Iterable

from candide.plugins.chip_layout import Layout, LayoutError, read_layout

PLACED = ".pnr.json"
_MOST_BYTES = 400_000_000


class ChipReader:
    """Any thread. `folder`: where the project's board is built, "" without one; `sources`: the project's files."""

    def __init__(self, root: pathlib.Path, folder: Callable[[], str], sources: Callable[[], Iterable[str]]):
        self._root, self._folder, self._sources = root, folder, sources
        self._reading = threading.Lock()
        self._read: tuple[tuple, Layout] | None = None
        self._observers: list[Callable[[], None]] = []

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """`callback` is called when a build ended, or a source changed."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def changed(self) -> None:
        for callback in list(self._observers):
            callback()

    def layout(self) -> Layout:
        placed = self._placed()
        said = placed.stat()
        if said.st_size > _MOST_BYTES:
            raise LayoutError("the placed design is too large to be shown")
        key = placed, said.st_mtime_ns, said.st_size
        with self._reading:
            if self._read is None or self._read[0] != key:
                report = placed.parent / "report.json"
                text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
                self._read = key, read_layout(placed.read_bytes(), text, self._root)
            return self._read[1]

    def is_old(self) -> bool:
        """Whether a source was changed since the design was placed."""
        try:
            made = self._placed().stat().st_mtime_ns
            return any((self._root / path).stat().st_mtime_ns > made for path in self._sources())
        except (OSError, LayoutError):
            return True

    def _placed(self) -> pathlib.Path:
        if not (folder := self._folder()):
            raise LayoutError("the project names no board: a chip is chosen with one, in fpga.toml")
        made = [path for path in (self._root / folder).glob(f"*{PLACED}") if path.is_file() and not path.is_symlink()]
        if not made:
            raise LayoutError("nothing was placed on the chip yet: build the project first")
        return max(made, key=lambda path: path.stat().st_mtime_ns)
