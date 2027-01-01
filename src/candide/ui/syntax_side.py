"""The languages coloured with KDE's definitions: read when the window opens, fetched when they are missing.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import contextlib
import logging
import os
import pathlib
import threading

import prism

from candide.core.syntax_download import (
    DownloadError,
    default_folder,
    download,
    is_complete,
)
from candide.ui.file_looks import highlight_of

_LOGGER = logging.getLogger(__name__)


class SyntaxSide:
    def __init__(self, window):
        self.w = window

    def start_syntax(self) -> None:
        if not prism.has_syntax:
            return
        folder = default_folder()
        if _has_definitions(folder):
            self.syntax_ready(folder)
        if not is_complete(folder):
            self.update_syntax(asked=False)

    def update_syntax(self, *, asked: bool = True) -> None:
        """`asked`: the user wants to hear of it; at start it is no news. One that runs already answers both."""
        self.w._syntax_asked = self.w._syntax_asked or asked
        if not prism.has_syntax or self.w._syntax_downloads:
            return
        self.w._syntax_downloads = True
        folder = default_folder()
        if self.w._path is not None:  # with no file open, nothing waits for these colours
            self.w.status.value = "Downloading syntax definitions\u2026"
        threading.Thread(
            target=self.fetch_syntax, args=(folder,), name="candide-syntax", daemon=True
        ).start()

    def fetch_syntax(self, folder: pathlib.Path) -> None:
        """On a background thread. A daemon thread, so closing Candide never waits for it."""
        try:
            download(folder)
        except DownloadError as error:
            _LOGGER.warning("syntax definitions offline: %s", error)
        except Exception:
            _LOGGER.exception("syntax definitions failed")
        self.w._post(lambda: self.syntax_downloaded(folder))

    def syntax_downloaded(self, folder: pathlib.Path) -> None:
        asked, self.w._syntax_asked, self.w._syntax_downloads = self.w._syntax_asked, False, False
        self.syntax_ready(folder, asked)

    def syntax_ready(self, folder: pathlib.Path, asked: bool = False) -> None:
        if _has_definitions(folder):
            prism.syntax_folder(folder)
        self.reapply_languages()
        if _has_definitions(folder) and asked:
            count = len(prism.syntax_names())
            self.w.status.value = f"{count} syntax definition{'s' if count != 1 else ''}"
        elif _has_definitions(folder):
            self.w._refresh_status()
        elif self.w._path is not None:  # it matters to the file that would be coloured
            self.w.status.value = "Syntax definitions: offline (built-in highlighting)"

    def reapply_languages(self) -> None:
        for path, document in self.w._documents.items():
            document.set_language(highlight_of(self.w.core, path))


def _has_definitions(folder: pathlib.Path) -> bool:
    with contextlib.suppress(OSError), os.scandir(folder) as entries:
        return any(entry.name.endswith(".xml") for entry in entries)
    return False
