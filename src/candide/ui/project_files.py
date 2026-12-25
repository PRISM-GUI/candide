"""The project's files, for a list to choose from: those git ignores, as a build folder, come after the project's own."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Executor, Future

from candide.ui.quick_open import LIMIT, rank
from candide.ui.search import files_in


class ProjectFiles:
    """Held by the window's Go to File; the agents' "@" asks it too."""

    def __init__(self, window, worker: Executor):
        self.w = window
        self._worker = worker
        self._ignored: frozenset[str] = frozenset()  # of the last look

    def look(self, then: Callable[[], None]) -> None:
        """Asks git what it ignores, as a list opens; `then` is called when that changed."""
        if (git := self.w._git.git) is not None:
            self._worker.submit(self._ignored_by, git).add_done_callback(lambda done: self.w._post(lambda: self._looked(done, then)))

    def _ignored_by(self, git) -> frozenset[str]:
        files = self.w.core.workspace.files()
        return frozenset(files).difference(files_in(files, "", git.ignored()))

    def _looked(self, done: Future, then: Callable[[], None]) -> None:
        if done.cancelled() or done.exception() is not None or done.result() == self._ignored:
            return
        self._ignored = done.result()
        then()

    def ranked(self, query: str, recent: list[str], limit: int = LIMIT) -> list[str]:
        """Best matches first. The ignored ones that were not opened lately wait until something is typed."""
        files, hidden = self.w.core.workspace.files(), self._ignored.difference(recent)
        found = rank([path for path in files if path not in hidden], query, recent, limit)
        if not query.strip() or len(found) == limit:
            return found
        return found + rank([path for path in files if path in hidden], query, limit=limit - len(found))
