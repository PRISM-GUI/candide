"""Edit > Document the Function: a documentation to fill in, in the way the project writes them. Held by the window, `w`. UI thread."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator

from candide.core.docstrings import Blank, blank_for, style_of
from candide.core.python_source import CannotChange

LABEL = "Document the Function"
_NEIGHBOURS, _LARGEST = 20, 200_000  # read to know their way


class DescribeSide:
    def __init__(self, window):
        self.w = window

    def act(self) -> None:
        document = self.w._documents.get(self.w._path)
        if document is None:
            self.w.status.value = "Open a file first"
        elif not self.w._library_files.refuse_library("edited here"):
            try:
                blank = self._blank(self.w._path, document)
            except CannotChange as why:
                self.w.status.value = f"{why}"
                return
            document.set_caret(*blank.at)
            document.insert_snippet(blank.snippet)
            document.focus()

    def fixes(self, path: str) -> list[tuple[str, Callable[[], None]]]:
        """For the list of Quick Fix, where it can be."""
        document = self.w._documents.get(path)
        if document is None or path in self.w._library or document.selection[0] != document.selection[1]:
            return []
        try:
            self._blank(path, document)
        except CannotChange:
            return []
        return [(LABEL, self.act)]

    def _blank(self, path: str, document) -> Blank:
        language = self.w.core.languages.for_path(path)
        name = language.id_of(path).removesuffix("react") if language is not None else ""
        style = style_of(itertools.chain([document.text], self._neighbours(path))) if name == "python" else ""
        return blank_for(document.text, document.caret[0], name, style)

    def _neighbours(self, path: str) -> Iterator[str]:
        """The other Python files of its folder, read one by one as they are asked for."""
        folder = (self.w.core.workspace.root / path).parent
        for file in itertools.islice(sorted(folder.glob("*.py")), _NEIGHBOURS):
            try:
                if file.stat().st_size <= _LARGEST and file.is_file() and not file.is_symlink():
                    yield file.read_text(errors="replace")
            except OSError:
                continue
