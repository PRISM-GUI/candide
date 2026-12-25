"""Files renamed outside Candide, in a terminal or by an agent: their tabs follow, and one line offers to
change what still names them."""

from __future__ import annotations

import functools
import logging
import threading
from pathlib import PurePosixPath

from candide.core.file_moves import moved
from candide.core.imports import CPP_SUFFIXES, PYTHON_SUFFIXES
from candide.core.js_moves import JS_SUFFIXES
from candide.core.outside_moves import Stamp, moves, stamps
from candide.core.refused import is_refused
from candide.ui.offers import Offer

_LOGGER = logging.getLogger(__name__)
_QUIET_SECONDS = 3.0  # without a change on disk: an agent that renames often changes the imports next
_MOST_OFFERS = 5
_FOLLOWED = PYTHON_SUFFIXES | CPP_SUFFIXES | JS_SUFFIXES  # simplify: others are only named in build files; every file could be looked at


class OutsideMoves:
    """Held by the window's FileMoves, `moves`."""

    def __init__(self, window, file_moves):
        self.w, self._moves = window, file_moves
        self._lock = threading.Lock()
        self._known: dict[str, Stamp] | None = None  # by the watching thread
        self._ours: list[tuple[str, str]] = []  # made by Candide, not seen on disk yet
        self._waiting: dict[str, str] = {}  # old name, new name: what names it is not all changed
        self._timer: threading.Timer | None = None
        threading.Thread(target=self._first_look, name="candide-moves", daemon=True).start()

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()

    def _first_look(self) -> None:
        with self._lock:
            if self._known is None:
                self._known = self._look({})

    def _look(self, known: dict[str, Stamp]) -> dict[str, Stamp]:
        workspace = self.w.core.workspace
        sources = [path for path in workspace.files() if PurePosixPath(path).suffix.lower() in _FOLLOWED]
        return stamps(workspace.root, sources, known)

    def disk_changed(self, paths: set[str]) -> None:
        """The watching thread."""
        with self._lock:
            before = self._known
            if before is None:  # the first look has not begun
                return
            self._known = self._look({path: stamp for path, stamp in before.items() if path not in paths})
            found = moves(before, self._known, lambda folder: (self.w.core.workspace.root / folder).exists())
        if found or self._waiting:
            self.w._post(functools.partial(self._changed, found))

    def followed(self, old: str, new: str) -> None:
        """Logic thread: Candide renamed it."""
        self._ours.append((old, new))

    def _changed(self, found: list[tuple[str, str]]) -> None:
        seen = [ours for ours in self._ours if any(_is_same(ours, move) for move in found)]
        self._ours = [ours for ours in self._ours if ours not in seen]
        for old, new in found:
            if not (any(_is_same(ours, (old, new)) for ours in seen) or (self.w.core.workspace.root / old).exists()):
                self._moves.follow_tabs(old, new)
                self._wait_for(old, new)
        if self._waiting:
            self.close()
            self._timer = threading.Timer(_QUIET_SECONDS, lambda: self.w._post(self._check))
            self._timer.daemon = True
            self._timer.start()

    def _wait_for(self, old: str, new: str) -> None:
        """A name that changes twice counts from the first to the last."""
        first = next((first for first, now in self._waiting.items() if now == old), old)
        self._waiting.pop(first, None)
        if first != new and len(self._waiting) < _MOST_OFFERS:
            self._waiting[first] = new

    def _check(self) -> None:
        texts = self.w.core.documents.texts()
        for old, new in self._waiting.items():
            self._look_for(old, new, texts, functools.partial(self._offer, old, new))

    def _look_for(self, old: str, new: str, texts: dict[str, str], then) -> None:
        """`then(edits, by hand)` on the logic thread."""
        def look() -> None:
            try:
                found = self._moves.edits_after(old, new, texts)
            except Exception:
                _LOGGER.exception("what names %s was not found", old)
                found = [], []
            self.w._post(functools.partial(then, *found))

        threading.Thread(target=look, name="candide-moves", daemon=True).start()

    def _offer(self, old: str, new: str, edits: list, _by_hand: list[str]) -> None:
        key = f"moved:{old}:{new}"
        if self._waiting.get(old) != new:
            return
        count = len({edit.path for edit in edits})
        if not count or is_refused(self.w.core.workspace.root, key):
            del self._waiting[old]
            self.w._offers.withdraw(key)
            return
        files = "1 file still names" if count == 1 else f"{count} files still name"
        self.w._offers.make(Offer(key, f"{old} is now {new}: {files} it as before.", "Change", functools.partial(self._change, old, new), "Leave them"))

    def _change(self, old: str, new: str) -> None:
        self._waiting.pop(old, None)
        texts = self.w.core.documents.texts()
        self._look_for(old, new, texts, functools.partial(self._changing, old, new, texts))

    def _changing(self, old: str, new: str, texts: dict[str, str], edits: list, by_hand: list[str]) -> None:
        as_before = {moved(path, new, old) or path: text for path, text in texts.items()}
        self.w.status.value = f"{old} is now {new}{self._moves.change_names(old, new, as_before, edits, by_hand)}"


def _is_same(ours: tuple[str, str], seen: tuple[str, str]) -> bool:
    """One of the two may be the folder of the other."""
    return moved(seen[0], *ours) == seen[1] or moved(ours[0], *seen) == ours[1]
