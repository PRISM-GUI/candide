"""The parts of the open files the user closed (code folding): kept for the next time a file is opened, and written at each
change, for a Candide that is killed."""

from __future__ import annotations

import logging

from candide.core.closed_sections import ClosedSections
from candide.core.last_word import LastWord

_LOGGER = logging.getLogger(__name__)
_LAST_WRITE_SECONDS = 2.0


class FoldedCode:
    """Held by the window, `w`; on its logic thread, but `stop`."""

    def __init__(self, window):
        self.w = window
        self._kept = ClosedSections(window.core.persist_dir)
        self._written = self._kept.text()
        self._saver = LastWord(self._kept.write, lambda error: _LOGGER.warning("what is folded is not kept: %s", error))

    def opened(self, source, name) -> None:
        """`name.path`: what the file is called now, after a rename too."""
        heads = {head for head, _count, _closed in source.sections}
        for head in reversed(self._kept.heads(name.path, source.text)):  # one in another first
            if head in heads:
                source.close_section(head)
        source.observe_sections(lambda _sections: self._changed(name.path))

    def moved(self, places: dict[str, str]) -> None:
        """Files that have another name now, by the one they had."""
        self._note(self.w._documents.keys() & places.keys())
        for old, new in places.items():
            self._kept.move(old, new)

    def paths(self) -> list[str]:
        return self._kept.paths()

    def stop(self) -> None:
        self._note(self._files())
        self._write()
        if not self._saver.close(_LAST_WRITE_SECONDS):
            _LOGGER.warning("the last folding is not written")

    def _changed(self, path: str) -> None:
        self._note({path} & self._files())
        self._write()

    def _files(self) -> set[str]:
        return self.w._documents.keys() - self.w._library

    def _note(self, paths: set[str]) -> None:
        for path in paths:
            document = self.w._documents[path]
            self._kept.note(path, document.text, [head for head, _count, closed in document.sections if closed])

    def _write(self) -> None:
        if (text := self._kept.text()) != self._written:
            self._written = text
            self._saver.put(text)
