"""Edit > Refactor > Extract Variable, Extract Function and Inline Variable: Candide does it for Python, the language server for the others. The new name is selected
wherever it is, so that one types a better one at once. Held by the window, `w`. UI thread, but where it is said."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable

from candide.core.python_extract import extract_function, extract_variable
from candide.core.python_inline import inline_variable
from candide.core.python_source import CannotChange, Change, Source
from candide.ui.editor_keys import select

_LOGGER = logging.getLogger(__name__)
_EXTRACTS = {"Extract Variable": extract_variable, "Extract Function": extract_function}
_INLINE = "Inline Variable"
_WORDS = {"Extract Variable": ("variable", "constant"), "Extract Function": ("function", "method"), _INLINE: ("variable", "constant")}  # in what servers call it


class ExtractSide:
    def __init__(self, window):
        self.w = window

    def act(self, label: str) -> None:
        path = self.w._path
        document = self.w._documents.get(path)
        if document is None:
            self.w.status.value = "Open a file first"
        elif self.w._library_files.refuse_library("edited here"):
            return
        elif document.language != "python":
            self._ask_server(label)
        else:
            try:
                self._make(path, self._change(label, document))
            except CannotChange as why:
                self.w.status.value = f"{why}"

    def fixes(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        """Those that can be made of the selection, for the list of Quick Fix."""
        document = self.w._documents.get(path)
        if document is None or path in self.w._library or document.language != "python":
            return []
        labels = _EXTRACTS if document.selection[0] != document.selection[1] else [_INLINE]
        return [(label, functools.partial(self.act, label)) for label in labels if self._can(label, document)]

    def _can(self, label: str, document) -> bool:
        try:
            self._change(label, document)
        except CannotChange:
            return False
        return True

    @staticmethod
    def _change(label: str, document) -> Change:
        if label == _INLINE:
            return inline_variable(document.text, tuple(document.caret))
        return _EXTRACTS[label](document.text, *sorted(document.selection))

    def _make(self, path: str, made: Change) -> None:
        document = self.w._documents[path]
        new = made.applied(document.text)
        Source(new)  # refused, rather than a file that Python cannot read
        self.w._changing.replace_text(path, new)
        size = len(made.name.encode())
        select(document, [((line, byte), (line, byte + size)) for line, byte in made.places])
        document.focus()
        self.w.status.value = made.note or ("Type its name" if made.name else "Inlined")

    # Other languages

    def _ask_server(self, label: str) -> None:
        here = self.w._selected_location()
        self.w.core.code_model.code_actions_async(here).add_done_callback(lambda future: self.w._post(lambda: self._answered(label, here.path, future)))

    def _answered(self, label: str, path: str, future) -> None:
        try:
            actions = [action for action in future.result() if _is_one(action, label)]
        except Exception as error:
            _LOGGER.exception("what can be extracted was not told")
            self.w.status.value = f"{label} failed: {error}"
            return
        if len(actions) == 1:
            self.w._changing.apply_fix(path, actions[0])
        elif actions:
            self.w._quick.choose([(action.title, functools.partial(self.w._changing.apply_fix, path, action)) for action in actions], f"{label}: which?")
        else:
            self.w.status.value = f"{label}: nothing for this selection, or this language's server does not do it"


def _is_one(action, label: str) -> bool:
    title = action.title.lower()
    return action.kind.startswith("refactor") and title.startswith(label.split()[0].lower()) and any(word in title for word in _WORDS[label])
