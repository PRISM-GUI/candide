"""What `candide` shows when started without a folder (from a desktop launcher, say): Open Folder…
and the recent folders. Choosing one ends this window's run; `candide.__main__` then opens it."""

from __future__ import annotations

import pathlib
from collections.abc import Callable

import prism

from candide.core.recent import RecentFolders


def shown(folder: pathlib.Path) -> str:
    """`folder` as the list shows it: under the home folder, from `~`."""
    home = pathlib.Path.home()
    return f"~/{folder.relative_to(home).as_posix()}" if folder.is_relative_to(home) else str(folder)


class StartWindow(prism.Model):
    heading = prism.label("Candide", heading=True)
    open_button = prism.button("Open Folder…")
    recent_title = prism.label("Recent folders")
    recent = prism.list_field([])
    message = prism.label("")

    def __init__(
        self,
        recent: RecentFolders,
        choose_files: Callable | None = None,
        quit: Callable[[], None] | None = None,
    ):
        super().__init__()
        self.chosen: pathlib.Path | None = None
        self._folders = recent.folders()
        self._choose_files = choose_files or prism.choose_files
        self._quit = quit or prism.quit
        self.recent.replace_all([shown(folder) for folder in self._folders])
        self.message.value = "" if self._folders else "No recent folders yet"
        self.open_button.observe(lambda _clicks: self._choose_files(self.picked, kind="folder", title="Open Folder"))
        self.recent.observe_selected(self._recent_selected)

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.heading),
                vb.hstack(lambda: (vb.widget(self.open_button), vb.spacer())),
                vb.widget(self.recent_title),
                vb.list(self.recent, selectable=True),
                vb.widget(self.message),
            )
        )

    def picked(self, paths: list[str], error: str) -> None:
        """The folder dialog's answer: no path when cancelled, `error` when there is no dialog."""
        if error:
            self.message.value = error
        elif paths:
            self.open(pathlib.Path(paths[0]))

    def open(self, folder: pathlib.Path) -> None:
        self.chosen = folder
        self._quit()

    def _recent_selected(self, index: int | None) -> None:
        if index is not None and index < len(self._folders):
            self.open(self._folders[index])
