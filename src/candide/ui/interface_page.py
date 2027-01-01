"""What the interface of the project's library became since a release, in a tab."""

from __future__ import annotations

import functools
from concurrent.futures import ThreadPoolExecutor

import prism

from candide.plugins.interface_changes import as_markdown, interface_changes, releases
from candide.ui.file_page import FilePage

_NOT_COMMITTED = ("The last commit", "HEAD")


class InterfacePage(FilePage):
    def __init__(self, window, since: str, number: int, worker: ThreadPoolExecutor):
        super().__init__(window, since, number, worker)
        self._text = ""
        self.noted = self._make("noted", prism.field(False))
        self.document = window.new_document("")
        self.document.set_link_click(functools.partial(window._follow_in_page, ""))

    def build(self, vb) -> None:
        vb.vstack(lambda: (vb.visible_if(self.noted, lambda: self.head(vb)), vb.text_view(self.document)))

    def chosen(self) -> None:
        """Read again each time it is shown: the files change meanwhile."""
        self.read()

    def read(self) -> None:
        git = self.w._git.git
        self._say(f"Reading what the library offered at {self.path}\u2026")
        self.later(lambda: _read(git, self.path), self._shown)

    def _shown(self, done) -> None:
        if (error := done.exception()) is not None:
            self._say(str(error))
            return
        self._say("")
        text = done.result()
        if text != self._text:  # else it stays where one reads
            self._text = text
            self.document.set_text(text, markdown=prism.has_markdown)

    def _say(self, note: str) -> None:
        self.note.value, self.noted.value = note, bool(note)


def _read(git, since: str) -> str:
    return as_markdown(interface_changes(git, since), since)


def choose_release(window) -> None:
    """Asks since which one, the newest first."""
    git = window._git.git
    if git is None:
        window.status.value = "This folder is not a git repository you trust"
        return

    def ask(done) -> None:
        if (error := done.exception()) is not None:
            window.status.value = str(error)
            return
        window._tabs.save_edited()  # what is compared is on the disk
        open_it = window._file_pages.open_interface
        rows = [(tag, functools.partial(open_it, tag)) for tag in done.result()]
        window._quick.choose([*rows, (_NOT_COMMITTED[0], functools.partial(open_it, _NOT_COMMITTED[1]))], "What the library offers, compared with\u2026")

    window._runner.submit(releases, git).add_done_callback(lambda done: window._post(lambda: ask(done)))
