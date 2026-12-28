"""A manual page (`man`) in a tab."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from candide.core.manual_pages import manual_page
from candide.ui.file_page import TextPage


class ManualPage(TextPage):
    def __init__(self, window, name: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, name, number, worker)
        self.read()

    def build(self, vb) -> None:
        vb.vstack(lambda: (self.head(vb), self.editor(vb)))

    def read(self) -> None:
        root = self.w.core.workspace.root
        self.later(lambda: manual_page(self.path, root), self._shown)

    def chosen(self) -> None:
        """It does not change."""

    def _shown(self, done) -> None:
        if self.failed(done):
            return
        self.note.value = f"The manual page of {self.path}"
        self.document.set_text(done.result())
