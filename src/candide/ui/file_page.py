"""What the pages of files that are not read as text have in common (ui/file_pages.py)."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.ui.late_fields import late_field

TEXT_TOO = (".svg", ".csv", ".tsv", ".jsonl", ".ndjson")


class FilePage:
    """A line that says what the file is, over what it shows."""

    def __init__(self, window, path: str, number: int, worker: ThreadPoolExecutor):
        self.w, self.path, self._worker = window, path, worker
        self._closed = False
        self._make = lambda what, field: late_field(window, field, f"page_{number}_{what}")
        self.note = self._make("note", prism.label("Reading\u2026"))
        self.as_text = self._make("text", prism.link("Open as text"))
        self.as_text.observe(lambda _clicks: window._open(path))

    def head(self, vb) -> None:
        vb.hstack(lambda: (vb.widget(self.note), self.path.lower().endswith(TEXT_TOO) and vb.widget(self.as_text), vb.spacer()))

    def close(self) -> None:
        self._closed = True

    def later(self, work: Callable[[], object], then: Callable[[Future], None]) -> None:
        """`work` on the worker, then `then` here unless the tab was closed."""
        future = self._worker.submit(work)
        future.add_done_callback(lambda done: self.w._post(lambda: None if self._closed or done.cancelled() else then(done)))
