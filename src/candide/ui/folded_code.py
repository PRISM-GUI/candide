"""The parts of the open files the user closed (code folding): kept for the next time a file is opened, and written shortly
after a change, for a Candide that is killed."""

from __future__ import annotations

import logging
import threading

from candide.core.closed_sections import ClosedSections
from candide.core.last_word import LastWord

_LOGGER = logging.getLogger(__name__)
# simplify: PRISM tells nobody that a section was closed, so the open files are looked at now and then.
_EVERY = 5.0  # seconds
_LAST_WRITE_SECONDS = 2.0


class FoldedCode:
    """Held by the window, `w`; on its logic thread, but `stop`."""

    def __init__(self, window):
        self.w = window
        self._kept = ClosedSections(window.core.persist_dir)
        self._written = self._kept.text()
        self._saver = LastWord(self._kept.write, lambda error: _LOGGER.warning("what is folded is not kept: %s", error))
        self._seen: dict[str, list[int]] = {}  # the closed ones of each open file, when last looked at
        self._stopped = threading.Event()
        threading.Thread(target=self._watch, name="candide-folded", daemon=True).start()

    def fold_again(self, source, path: str) -> None:
        self._seen.pop(path, None)
        heads = {head for head, _count, _closed in source.sections}
        for head in reversed(self._kept.heads(path, source.text)):  # one in another first
            if head in heads:
                source.close_section(head)

    def moved(self, places: dict[str, str]) -> None:
        """Files that have another name now, by the one they had."""
        self._note(self.w._documents.keys() & places.keys())
        for old, new in places.items():
            self._kept.move(old, new)
            self._seen.pop(old, None)

    def paths(self) -> list[str]:
        return self._kept.paths()

    def stop(self) -> None:
        self._stopped.set()
        self._note(self._files())
        self._write()
        if not self._saver.close(_LAST_WRITE_SECONDS):
            _LOGGER.warning("the last folding is not written")

    def _watch(self) -> None:
        while not self._stopped.wait(_EVERY):
            self.w._post(self._look)

    def _look(self) -> None:
        changed = {path for path in self._files() if self._closed_in(path) != self._seen.get(path)}
        self._note(changed)
        self._write()

    def _files(self) -> set[str]:
        return self.w._documents.keys() - self.w._library

    def _closed_in(self, path: str) -> list[int]:
        return [head for head, _count, closed in self.w._documents[path].sections if closed]

    def _note(self, paths: set[str]) -> None:
        for path in paths:
            self._seen[path] = self._closed_in(path)
            self._kept.note(path, self.w._documents[path].text, self._seen[path])

    def _write(self) -> None:
        if (text := self._kept.text()) != self._written:
            self._written = text
            self._saver.put(text)
