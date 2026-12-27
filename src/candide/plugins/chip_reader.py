"""The placed design of an FPGA project's last build, read when asked and again only when a build made another; and the whole
chip's outline, which never changes."""

from __future__ import annotations

import pathlib
import threading
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING

from candide.plugins.chip_changes import before_of
from candide.plugins.chip_layout import Layout, LayoutError, read_layout

if TYPE_CHECKING:
    from candide.plugins.chip_outline import ChipOutlines, Outline

PLACED = ".pnr.json"
REPORT = "report.json"
_MOST_BYTES = 400_000_000


class ChipReader:
    """Any thread. `folder`: where the project's board is built, "" without one; `sources`: the project's files; `outlines`: the
    whole chip's, when the project names a board."""

    def __init__(
        self, root: pathlib.Path, folder: Callable[[], str], sources: Callable[[], Iterable[str]], outlines: ChipOutlines | None = None
    ):
        self._root, self._folder, self._sources = root, folder, sources
        self._outlines = outlines
        self._reading = threading.Lock()
        self._read: dict[str, tuple[tuple, Layout]] = {}  # of the last build and of the one before, by the file's name
        self._observers: list[Callable[[], None]] = []

    def outline(self) -> Outline | None:
        """Where the whole chip has its memories, its multipliers and its pins. None when it cannot be had, or not yet: `observe` says when."""
        return None if self._outlines is None else self._outlines.outline(self.changed)

    def observe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """`callback` is called when a build ended, a source changed, or the chip's outline came. Any thread."""
        self._observers.append(callback)
        return lambda: self._observers.remove(callback) if callback in self._observers else None

    def changed(self) -> None:
        for callback in list(self._observers):
            callback()

    def layout(self) -> Layout:
        placed = self._placed()
        return self._layout(placed, placed.with_name(REPORT))

    def before(self) -> Layout | None:
        """What the build before the last one made; None when there is none that can be read."""
        try:
            placed = self._placed()
            old = placed.with_name(before_of(placed.name))
            return self._layout(old, placed.with_name(before_of(REPORT))) if old.is_file() and not old.is_symlink() else None
        except (OSError, LayoutError):
            return None

    def _layout(self, placed: pathlib.Path, report: pathlib.Path) -> Layout:
        said = placed.stat()
        if said.st_size > _MOST_BYTES:
            raise LayoutError("the placed design is too large to be shown")
        key = placed, said.st_mtime_ns, said.st_size
        with self._reading:
            if (read := self._read.get(placed.name)) is None or read[0] != key:
                text = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
                read = self._read[placed.name] = key, read_layout(placed.read_bytes(), text, self._root)
            return read[1]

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
