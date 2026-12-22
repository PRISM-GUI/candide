"""What `candide` shows when started without a folder (from a desktop launcher, say): Open Folder…,
Clone from GitHub… and the recent folders. Choosing one ends this window's run; `candide.__main__` then opens it."""

from __future__ import annotations

import pathlib
import queue
from collections.abc import Callable

import prism

from candide.core.recent import RecentFolders
from candide.plugins.github import GitHub
from candide.ui.clone_form import CloneForm


def shown(folder: pathlib.Path) -> str:
    """`folder` as the list shows it: under the home folder, from `~`."""
    home = pathlib.Path.home()
    if folder == home:
        return "~"
    return f"~/{folder.relative_to(home).as_posix()}" if folder.is_relative_to(home) else str(folder)


class StartWindow(prism.Model):
    heading = prism.label("Candide", heading=True)
    open_button = prism.button("Open Folder…")
    recent_title = prism.label("Recent folders")
    recent = prism.list_field([])
    message = prism.label("")
    cl_open = prism.button("Clone from GitHub…", primary=False)
    cl_popup = prism.popup(modal=True, width=560)
    cl_query = prism.text_field("", placeholder="Search your repositories, or type an address")
    cl_list = prism.list_field([])
    cl_message = prism.label("")
    cl_parent = prism.label("")
    cl_into = prism.button("Change…", primary=False)
    cl_go = prism.button("Clone")
    cl_cancel = prism.button("Cancel", primary=False)
    cl_idle = prism.field(True)
    calls = prism.channel(0)

    def __init__(
        self,
        recent: RecentFolders,
        choose_files: Callable | None = None,
        quit: Callable[[], None] | None = None,
        github: GitHub | None = None,
    ):
        super().__init__()
        self.chosen: pathlib.Path | None = None
        self._folders = recent.folders()
        self.choose_files = choose_files or prism.choose_files
        self._quit = quit or prism.quit
        self.recent.replace_all([shown(folder) for folder in self._folders])
        self.message.value = "" if self._folders else "No recent folders yet"
        self.open_button.observe(lambda _clicks: self.choose_files(self.picked, kind="folder", title="Open Folder"))
        self.recent.observe_selected(self._recent_selected)
        self._posted: queue.SimpleQueue = queue.SimpleQueue()
        self.calls.observe(lambda _value: self._run_posted())
        parent = self._folders[0].parent if self._folders else pathlib.Path.home()
        self._clone = CloneForm(self, parent, github)

    def view(self, vb):
        vb.vstack(
            lambda: (
                vb.widget(self.heading),
                vb.hstack(lambda: (vb.widget(self.open_button), vb.widget(self.cl_open), vb.spacer())),
                vb.widget(self.recent_title),
                vb.list(self.recent, selectable=True),
                vb.widget(self.message),
                vb.popup(self.cl_popup, self._clone.build),
            )
        )

    def shown(self, folder: pathlib.Path) -> str:
        return shown(folder)

    def post(self, call: Callable[[], None]) -> None:
        """Any thread: runs `call` on the logic thread."""
        self._posted.put(call)
        self.calls.send(0)

    def _run_posted(self) -> None:
        while not self._posted.empty():
            self._posted.get()()

    def close(self) -> None:
        self._clone.close()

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
