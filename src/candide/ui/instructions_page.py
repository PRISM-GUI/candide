"""The instructions of the program one debugs, round where it stopped, in a tab: read again at each stop."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor

from candide.ui.file_page import FilePage


class InstructionsPage(FilePage):
    def __init__(self, window, _expression: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, "", number, worker)
        self.document = window.new_document("")
        self.read()

    def build(self, vb) -> None:
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(self.note), vb.spacer())),
                vb.code_editor(self.document, read_only=True, minimap=False),
            )
        )

    def read(self) -> None:
        self.later(lambda: self.w.core.commands.run("debug.instructions"), self._shown)

    def stopped(self, _is_shown: bool) -> None:
        self.read()

    def chosen(self) -> None:
        """It is read at each stop."""

    def _shown(self, done: Future) -> None:
        if (error := done.exception()) is not None:
            self.note.value = str(error)
            return
        self.note.value = ""
        self.document.set_text(done.result())
