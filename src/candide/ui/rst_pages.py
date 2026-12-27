"""The pages of reStructuredText files, shown beside their editors as Markdown ones are. docutils takes a tenth of a second
for a long page: it reads them in the background, the last text only."""

from __future__ import annotations

import concurrent.futures
import functools
import logging

from candide.core.files import project_text
from candide.core.workspace import names_a_project_file

_LOGGER = logging.getLogger(__name__)


def is_rst(path: str) -> bool:
    return path.lower().endswith((".rst", ".rest"))


class RstPages:
    def __init__(self, window) -> None:
        self.w = window
        self._reader = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-rst")
        self._waiting: dict[str, str] = {}  # by path: the text to show, the reader not having begun
        self._pages: dict[str, str] = {}  # as Markdown

    def stop(self) -> None:
        self._waiting.clear()
        self._reader.shutdown(wait=False, cancel_futures=True)

    def closed(self, path: str) -> None:
        self._waiting.pop(path, None)
        self._pages.pop(path, None)

    def text(self, path: str) -> str:
        """The page as Markdown, its headings at the lines of the file's."""
        if path not in self._pages:
            self._pages[path] = self._markdown(path, self.w._documents[path].text)
        return self._pages[path]

    def show(self, path: str) -> None:
        is_asked = path in self._waiting
        self._waiting[path] = self.w._documents[path].text
        if not is_asked:
            self._reader.submit(self._read, path)

    def _read(self, path: str) -> None:
        text = self._waiting.pop(path, None)
        if text is None:
            return
        try:
            page = self._markdown(path, text)
        except Exception:
            _LOGGER.exception("cannot show %s as a page", path)
            return
        self.w._post(functools.partial(self._shown, path, page))

    def _markdown(self, path: str, text: str) -> str:
        from candide.core.rst_page import markdown_of  # docutils: not when the window opens

        return markdown_of(text, path, self._text_of)

    def _text_of(self, path: str) -> str | None:
        core = self.w.core
        return project_text(core.workspace.root, core.documents.texts(), path) if names_a_project_file(path) else None

    def _shown(self, path: str, page: str) -> None:
        if path in self.w._rendered and path not in self._waiting:
            self._pages[path] = page
            self.w.show_page(path, page)
