"""The start window's "Clone from GitHub…": the user's repositories, searched by typing, or any
address, cloned into a folder picked here. Held by the window, `w`: its cl_* fields."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from candide.plugins.clone import Clone, CloneError, is_address
from candide.plugins.github import GitHub
from candide.plugins.github_model import RemoteRepository

_SHOWN = 12


def matching(repositories: list[RemoteRepository], query: str) -> list[RemoteRepository]:
    """The ones whose name or description has every word typed, in their order."""
    words = query.lower().split()
    return [r for r in repositories if all(w in f"{r.name} {r.description}".lower() for w in words)][:_SHOWN]


def repository_label(repository: RemoteRepository) -> str:
    private = " (private)" if repository.private else ""
    about = f" — {repository.description}" if repository.description else ""
    return f"{repository.name}{private}{about}"


class CloneForm:
    def __init__(self, window, github: GitHub | None = None):
        self.w = window
        self._github = github or GitHub(pathlib.Path.home())
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-clone")
        self._repositories: list[RemoteRepository] | None = None  # None: not read yet
        self._listed: list[RemoteRepository] = []
        self._clone: Clone | None = None
        self._picked_folder = False  # the user chose the folder to clone into
        self._choose_parent(pathlib.Path.home())
        window.cl_open.observe(lambda _clicks: self.open())
        window.cl_query.observe(lambda _text: self._show_matches())
        window.cl_query.on_submit(lambda _text: self.start())
        window.cl_list.observe_selected(self._picked)
        window.cl_into.observe(lambda _clicks: self._ask_parent())
        window.cl_go.observe(lambda _clicks: self.start())
        window.cl_cancel.observe(lambda _clicks: self.cancel())

    def ask_parent(self, where: Callable[[], pathlib.Path]) -> None:
        """The folder a clone goes in, read on its worker: it is found among folders on a disk that may not answer."""
        self._submit(where, then=self._parent_read)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.enabled_if(w.cl_idle, lambda: vb.widget(w.cl_query)),
                vb.visible_if(w.cl_idle, lambda: vb.list(w.cl_list, selectable=True)),
                vb.widget(w.cl_message),
                vb.hstack(
                    lambda: (
                        vb.widget(w.cl_parent),
                        vb.spacer(),
                        vb.enabled_if(w.cl_idle, lambda: vb.widget(w.cl_into)),
                    )
                ),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.cl_cancel),
                        vb.enabled_if(w.cl_idle, lambda: vb.widget(w.cl_go)),
                    )
                ),
            )
        )

    def open(self) -> None:
        self.w.cl_popup.open = True
        if self._repositories is None:
            self.w.cl_message.value = "Reading your repositories…"
            self._submit(self._read, then=self._read_done)

    def start(self) -> None:
        """Clones the address typed, or the only repository that matches."""
        w = self.w
        if self._clone is not None:
            return
        typed = w.cl_query.value.strip()
        address = typed if is_address(typed) or len(self._listed) != 1 else self._listed[0].name
        if not is_address(address):
            w.cl_message.value = "Choose a repository, or type owner/name or an address"
            return
        try:
            self._clone = Clone(address, self._parent)
        except CloneError as error:
            w.cl_message.value = str(error)
            return
        w.cl_idle.value = False
        w.cl_message.value = f"Cloning {address}…"
        self._submit(self._clone.run, then=self._cloned)

    def cancel(self) -> None:
        if self._clone is None:
            self.w.cl_popup.open = False
        else:
            self._clone.cancel()

    def close(self) -> None:
        """Ends a clone still running."""
        if self._clone is not None:
            self._clone.cancel()
        self._worker.shutdown(wait=True, cancel_futures=True)

    def _read(self) -> list[RemoteRepository]:
        problem = self._github.problem()
        if problem is not None:
            raise CloneError(f"{problem}. You can still type an address.")
        return self._github.repositories()

    def _read_done(self, future) -> None:
        try:
            self._repositories = future.result()
        except (CloneError, RuntimeError, OSError) as error:
            self.w.cl_message.value = str(error)
            return
        if self._clone is None:
            self.w.cl_message.value = ""
        self._show_matches()

    def _show_matches(self) -> None:
        self._listed = matching(self._repositories or [], self.w.cl_query.value)
        self.w.cl_list.replace_all([repository_label(r) for r in self._listed])

    def _picked(self, index: int | None) -> None:
        if index is not None and index < len(self._listed):
            self.w.cl_query.value = self._listed[index].name

    def _ask_parent(self) -> None:
        def chosen(paths: list[str], error: str) -> None:
            if error:
                self.w.cl_message.value = error
            elif paths:
                self._picked_folder = True
                self._choose_parent(pathlib.Path(paths[0]))

        self.w.choose_files(chosen, kind="folder", title="Clone into")

    def _parent_read(self, future) -> None:
        if not self._picked_folder:  # what the user chose there stays
            self._choose_parent(future.result())

    def _choose_parent(self, folder: pathlib.Path) -> None:
        self._parent = folder
        self.w.cl_parent.value = f"Into {self.w.shown(folder)}"

    def _cloned(self, future) -> None:
        self._clone = None
        self.w.cl_idle.value = True
        try:
            folder = future.result()
        except (CloneError, OSError) as error:
            self.w.cl_message.value = str(error)
            return
        self.w.open(folder)

    def _submit(self, call: Callable, then: Callable) -> None:
        self._worker.submit(call).add_done_callback(lambda done: self.w.post(lambda: then(done)))
