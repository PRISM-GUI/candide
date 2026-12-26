"""Edit > Extract Variable and Extract Function: Candide does it for Python, the language server for the others. The new name is selected
wherever it is, so that one types a better one at once. Held by the window, `w`. UI thread, but where it is said."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable

from candide.core.python_extract import CannotExtract, Extracted, extract_function, extract_variable
from candide.ui.editor_keys import select

_LOGGER = logging.getLogger(__name__)
_EXTRACTS = {"Extract Variable": extract_variable, "Extract Function": extract_function}
_WORDS = {"Extract Variable": ("variable", "constant"), "Extract Function": ("function", "method")}  # in what servers call it


class ExtractSide:
    def __init__(self, window):
        self.w = window

    def act(self, label: str) -> None:
        path = self.w._path
        document = self.w._documents.get(path)
        if document is None:
            self.w.status.value = "Open a file first"
        elif self.w._refuse_library("edited here"):
            return
        elif document.language != "python":
            self._ask_server(label)
        else:
            try:
                self._make(path, self._extracted(label, document))
            except CannotExtract as why:
                self.w.status.value = f"{why}"

    def fixes(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        """Those that can be made of the selection, for the list of Quick Fix."""
        document = self.w._documents.get(path)
        if document is None or path in self.w._library or document.language != "python" or document.selection[0] == document.selection[1]:
            return []
        return [(label, functools.partial(self.act, label)) for label in _EXTRACTS if self._can(label, document)]

    def _can(self, label: str, document) -> bool:
        try:
            self._extracted(label, document)
        except CannotExtract:
            return False
        return True

    @staticmethod
    def _extracted(label: str, document) -> Extracted:
        return _EXTRACTS[label](document.text, *sorted(document.selection))

    def _make(self, path: str, made: Extracted) -> None:
        document = self.w._documents[path]
        self.w._replace_text(path, made.applied(document.text))
        size = len(made.name.encode())
        select(document, [((line, byte), (line, byte + size)) for line, byte in made.places])
        document.focus()
        self.w.status.value = made.note or "Type its name"

    # Other languages

    def _ask_server(self, label: str) -> None:
        here = self.w._selected_location()
        self.w.core.code_model.code_actions_async(here).add_done_callback(lambda future: self.w._post(lambda: self._answered(label, here.path, future)))

    def _answered(self, label: str, path: str, future) -> None:
        try:
            actions = [action for action in future.result() if _is_one(action, _WORDS[label])]
        except Exception as error:
            _LOGGER.exception("what can be extracted was not told")
            self.w.status.value = f"{label} failed: {error}"
            return
        if len(actions) == 1:
            self.w._apply_fix(path, actions[0])
        elif actions:
            self.w._quick.choose([(action.title, functools.partial(self.w._apply_fix, path, action)) for action in actions], f"{label}: which?")
        else:
            self.w.status.value = f"{label}: nothing for this selection, or this language's server does not do it"


def _is_one(action, words: tuple[str, ...]) -> bool:
    title = action.title.lower()
    return action.kind.startswith("refactor") and title.startswith("extract") and any(word in title for word in words)
