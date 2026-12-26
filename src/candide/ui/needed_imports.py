"""The import or the `#include` that a name taken from the completions needs."""

import functools
from collections.abc import Callable

from candide.core.edits import still_fit
from candide.ui.editor_lsp import Taken, answer_of


class NeededImports:
    def __init__(self, window):
        self.w = window

    def taken(self, path: str, item: tuple, text: Callable[[], str], apply: Callable[[list], None]) -> None:
        """`text`: of `path` as it is; `apply`: edits to it. Called before the name is written: what is known then undoes
        with it, and rust-analyzer answers only about the text that it offered the name in."""
        taken = self.w._lsp.taken(path, item)
        if taken is None:
            return
        if taken.completion.edits:
            apply(list(taken.completion.edits))
        elif taken.completion.asked_later is not None:
            asked = self.w.core.code_model.completion_edits_async(path, taken.completion)
            asked.add_done_callback(lambda future: self.w._post(functools.partial(self._came, taken, future, text, apply)))

    def _came(self, taken: Taken, future, text: Callable[[], str], apply: Callable[[list], None]) -> None:
        """The user may have typed meanwhile."""
        edits = answer_of(future)
        if not edits:
            return
        if still_fit(edits, taken.text, text(), taken.line):
            apply(edits)
        else:
            self.w.status.value = f"The import of {taken.completion.label} was not added: the text above it changed meanwhile"
