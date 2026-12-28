"""Files outside the project, read only: where a definition leads.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import pathlib

from candide.core.files import read_regular
from candide.core.workspace import is_library

_MAX_LIBRARY_BYTES = 20_000_000


class LibraryFiles:
    def __init__(self, window):
        self.w = window

    def refuse_library(self, verb: str) -> bool:
        """True, saying so, when the shown tab is a library file."""
        if self.w._path not in self.w._library:
            return False
        self.w.status.value = f"{pathlib.PurePath(self.w._path).name} is a library file: it is not {verb}"
        return True

    def is_library(self, path: str) -> bool:
        return is_library(self.w.core.workspace.root, path)

    def open_library(self, path: str) -> None:
        """A file outside the workspace (a debugged frame's library): a read-only tab, kept
        out of the documents the project and its language servers share."""
        try:
            text = read_regular(
                self.w.core.workspace.root / path, _MAX_LIBRARY_BYTES, allow_symlink=True
            ).decode("utf-8").replace("\r\n", "\n")
        except (OSError, ValueError) as error:
            self.w.status.value = f"{path} cannot be shown: {error}"
            return
        if path not in self.w._documents:
            self.w._library.add(path)
            self.w._new_document(path, text, library=True)
        if path in self.w.open_files.to_list():
            self.w.current_file.value = path
        else:
            self.w.open_files.push(path)
        self.w._path = path
        self.w._refresh_status()
        self.w._marks.refresh_problems()
