"""A manual page (`man`) in a tab."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from candide.core.manual_pages import manual_page
from candide.ui.file_page import FilePage


class ManualPage(FilePage):
    def __init__(self, window, name: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, name, number, worker)
        self.document = window.new_document("")
        self.read()

    def build(self, vb) -> None:
        vb.vstack(lambda: (self.head(vb), vb.code_editor(self.document, read_only=True, minimap=False)))

    def read(self) -> None:
        root = self.w.core.workspace.root
        self.later(lambda: manual_page(self.path, root), self._shown)

    def chosen(self) -> None:
        """It does not change."""

    def _shown(self, done) -> None:
        if done.exception() is not None:
            self.note.value = str(done.exception())
            return
        self.note.value = f"The manual page of {self.path}"
        self.document.set_text(done.result())
