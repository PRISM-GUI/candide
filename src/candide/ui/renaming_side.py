"""F2: a name changed everywhere it is used.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import logging

from candide.core.code_model import RenameError
from candide.core.project_changes import touches_files
from candide.ui.editor_lsp import is_outside
from candide.ui.rename import rename_summary, word_at

_LOGGER = logging.getLogger(__name__)


class Renaming:
    def __init__(self, window):
        self.w = window

    def build_rename(self, vb):
        vb.vstack(lambda: (vb.widget(self.w.rename_title), vb.widget(self.w.rename_name)))

    def word_at_caret(self) -> str:
        if (here := self.w._caret_location()) is None:
            return ""
        block, byte = self.w._documents[here.path].caret
        return word_at(self.w._open_text(here.path).split("\n")[block], byte)

    def show_rename(self) -> None:
        here, word = self.w._going.name_at_caret()
        if here is None:
            return
        if not word:
            self.w.status.value = "No symbol at the caret to rename"
            return
        self.w._rename_at = (here, word)
        self.w.rename_title.value = f"Rename {word} to"
        self.w.rename_name.value = word
        self.w.rename_popup.open = True
        self.w.rename_name.focus()

    def rename(self, new_name: str) -> None:
        self.w.rename_popup.open = False
        here, old = self.w._rename_at
        new_name = new_name.strip()
        if not new_name or new_name == old:
            return
        self.w.core.code_model.rename_async(here, new_name).add_done_callback(
            lambda future: self.w._post(lambda: self.renamed(f"Rename {old} to {new_name}", future, old))
        )

    def renamed(self, title: str, future, old: str = "") -> None:
        try:
            edits = future.result()
        except RenameError as error:
            self.w.status.value = f"Cannot rename: {error}"
            return
        except Exception as error:
            _LOGGER.exception("rename failed")
            self.w.status.value = f"Rename failed: {error}"
            return
        if touches_files(edits):
            self.w._changes.make(title, edits)
            return
        edits = [edit for edit in self.w._notebooks.once(edits) if not is_outside(edit.path)]
        if not edits:
            self.w.status.value = "Nothing to rename"
            return
        left = self.w._changing.apply_everywhere(self.w._notebooks.edit_cells(edits))
        done = rename_summary([edit for edit in edits if edit.path not in left])
        kept = [*left, *(["the lines that start with % or !"] if old and self.w._notebooks.not_read(old) else [])]
        self.w.status.value = f"{done}; not in {', '.join(kept)}" if kept else done
