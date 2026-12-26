"""The completions of a page and of a paper that need no language server: what a link leads to, labels, keys of the bibliography, files."""

from __future__ import annotations

import functools
import pathlib

from candide.core import latex_names
from candide.core.files import project_text
from candide.ui import page_completions
from candide.ui.editor_lsp import line_of

_PAGES, _PAPERS = (".md", ".markdown"), (".tex",)
_OPENS_IN_PAPERS = ("{", ",")


def opens_after(path: str) -> tuple[str, ...]:
    """What opens the list by itself, as a dot does in code."""
    return page_completions.OPENS if path.lower().endswith(_PAGES) else _OPENS_IN_PAPERS if path.lower().endswith(_PAPERS) else ()


class NamesOffered:
    """Held by the window, `w`. UI thread."""

    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root

    def at(self, path: str, line: int, byte: int) -> list[tuple]:
        is_page = path.lower().endswith(_PAGES)
        if not is_page and not path.lower().endswith(_PAPERS):
            return []
        before = line_of(self.w._documents[path].text, line).encode()[:byte].decode(errors="ignore")
        files = self.w.core.workspace.files()
        if is_page:
            return page_completions.offered(path, before, files, self._text_of)
        names, typed = latex_names.offered(path, before, files, self._text_of)
        return [(name.text, name.text, name.about, False, (typed, 0)) for name in names]

    def _text_of(self, path: str) -> str | None:
        if path in self.w._documents:
            return self.w._documents[path].text
        try:
            return _read(self._root, path, (self._root / path).stat().st_mtime_ns)
        except OSError:
            return None


@functools.lru_cache(128)
def _read(root: pathlib.Path, path: str, _written: int) -> str | None:
    """Asked at each letter typed."""
    return project_text(root, {}, path)
