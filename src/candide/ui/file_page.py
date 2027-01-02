"""What the pages of files that are not read as text have in common (ui/file_pages.py)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import prism


TEXT_TOO = (".svg", ".csv", ".tsv", ".jsonl", ".ndjson")



def _drop(done: Future) -> None:
    if not done.cancelled() and done.exception() is None and hasattr(made := done.result(), "close"):
        made.close()


class FilePage:
    """A line that says what the file is, over what it shows."""

    def __init__(self, window, path: str, number: int | str, worker: ThreadPoolExecutor):
        self.w, self.path, self._worker = window, path, worker
        self._closed = False
        self.opens_as_text = path.lower().endswith(TEXT_TOO)
        self._make = lambda what, field: window.new_field(field, f"page_{number}_{what}")
        self.note = self._make("note", prism.label("Reading\u2026"))
        self.as_text = self._make("text", prism.link("Open as text"))
        self.as_text.observe(lambda _clicks: window._open(path))

    def head(self, vb) -> None:
        vb.hstack(lambda: (vb.widget(self.note), self.opens_as_text and vb.widget(self.as_text), vb.spacer()))

    def close(self) -> None:
        self._closed = True

    def later(self, work: Callable[[], object], then: Callable[[Future], None]) -> None:
        """`work` on the worker, then `then` here unless the tab was closed: what was made, such as a file to close, is closed."""
        future = self._worker.submit(work)
        future.add_done_callback(lambda done: self.w._post(lambda: _drop(done) if self._closed or done.cancelled() else then(done)))


class TextPage(FilePage):
    """A page whose text is read on the worker, then shown in an editor one cannot type in."""

    def __init__(self, window, path: str, number: int | str, worker: ThreadPoolExecutor):
        super().__init__(window, path, number, worker)
        self.document = window.new_document("")

    def editor(self, vb):
        """What shows the text: no typing, no map of the file beside it."""
        return vb.code_editor(self.document, read_only=True, minimap=False)

    def failed(self, done) -> bool:
        """Puts what went wrong in the note, and says whether it did."""
        if (error := done.exception()) is not None:
            self.note.value = str(error)
            return True
        return False
