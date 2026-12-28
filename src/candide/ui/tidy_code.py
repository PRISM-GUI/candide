"""Organize Imports, and what the settings ask to do at each save: the imports, then the format."""

from __future__ import annotations

import logging

from candide.core import server_choice
from candide.core.code_model import TextEdit

_LOGGER = logging.getLogger(__name__)
_NOT_SORTED, _NOT_FORMATTED = "its imports were left as they are", "not formatted"


class TidyCode:
    """Held by the window, `w`. UI thread only."""

    def __init__(self, window):
        self.w = window

    def organize_imports(self) -> None:
        path = self.w._path
        if path is None or self.w.core.documents.get(path) is None:
            self.w.status.value = "Open a file of the project first"
            return
        self._ask(self.w.core.code_model.organize_imports_async(path), path, self._organized)

    def saved(self, path: str) -> None:
        """The file is saved first: a slow or absent program never holds a save back."""
        settings, w = self.w.core.settings.current, self.w
        steps = []
        if settings.organize_imports_on_save:
            steps.append((w.core.code_model.organize_imports_async, _NOT_SORTED))
        language = w.core.languages.for_path(path)
        if settings.format_on_save and (language is None or server_choice.formats_on_save(language)):
            steps.append((w._changing.formatting, _NOT_FORMATTED))
        self._run(path, steps)

    def _run(self, path: str, steps: list) -> None:
        if not steps or path not in self.w._documents:
            return
        (ask, failed), *rest = steps

        def then(path: str, asked_on: str, future) -> None:
            if (error := future.exception()) is not None:
                self.w.status.value = f"Saved, but {failed}: {error}"
            elif not self._is_as_asked(path, asked_on):
                return  # typed in since: the next save does it
            elif edits := _of(path, future.result()):
                self.w._changing.apply_edits(path, edits)
                self.w._write(path)
            self._run(path, rest)

        self._ask(ask(path), path, then)

    def _ask(self, future, path: str, then) -> None:
        asked_on = self.w._documents[path].text
        future.add_done_callback(lambda future: self.w._post(lambda: then(path, asked_on, future)))

    def _organized(self, path: str, asked_on: str, future) -> None:
        try:
            edits = _of(path, future.result())
        except Exception as error:
            _LOGGER.exception("the imports could not be organized")
            self.w.status.value = f"Organize Imports failed: {error}"
            return
        if not edits:
            self.w.status.value = "The imports are in order, or nothing here can organize them"
        elif not self._is_as_asked(path, asked_on):
            self.w.status.value = "The file changed meanwhile: organize its imports again"
        else:
            self.w._changing.apply_edits(path, edits)
            self.w.status.value = "Imports organized"

    def _is_as_asked(self, path: str, asked_on: str) -> bool:
        return path in self.w._documents and self.w._documents[path].text == asked_on


def _of(path: str, changes: list) -> list[TextEdit]:
    """Only the file asked about is changed."""
    return [change for change in changes if isinstance(change, TextEdit) and change.path == path]
