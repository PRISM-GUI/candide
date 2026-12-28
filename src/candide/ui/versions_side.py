"""The window's side of a version control that is not git: the branch, the changes with their letters, the message box
and the history. Every call of the program runs on one worker; what it read is posted back to the logic thread, where the
window's fields are set."""

from __future__ import annotations

import concurrent.futures
import functools
import threading
from collections.abc import Callable
from typing import NamedTuple

from candide.core.declared_versions import Commit, paths_to_commit
from candide.core.trust import Trust
from candide.ui import panel_icons
from candide.ui.git_view import LetterRows, Row, after_discarding, bars, file_row
from candide.ui.git_window import BARS_DELAY, last_line
from candide.plugins.versions import Versions

PANEL = "versions"
_OFF = "Trust this folder to see its changes"
_OPEN = ("Open diff", "Open file")
_ADD = "Add"  # a file the control does not follow yet
_DISCARD = "Discard changes\u2026"


def _said_of(commit: Commit) -> str:
    """Who made the commit, and when."""
    return ", ".join(part for part in (commit.author, commit.date) if part)


def _menu_of(letter: str) -> list[str]:
    """The right-click items of a changed file: Add is only for one the control does not follow."""
    return [*_OPEN, *([_ADD] if letter == "?" else []), _DISCARD]


class VersionRows(LetterRows):
    """Rows that keep what they show: a changed file's letter and folder, or a commit's author and date."""


class _Seen(NamedTuple):
    """What the worker read of the working copy."""

    changes: list[tuple[str, str]]
    heads: dict[str, str | None]  # the open files as they were committed
    history: list[Commit]
    branch: str


class VersionsSide:
    """Held by the window, `w`: the Changes panel of the version control that is not git, its letters in the file tree,
    the bars beside the open files, and its history. In a folder nobody trusts it runs nothing and says so."""

    def __init__(self, window):
        self.w = window
        self.versions: Versions | None = window.core.versions
        self._letters: dict[str, str] = {}
        self._heads: dict[str, str | None] = {}
        self._last: list[Commit] = []  # the newest one, when the open files were read
        self._rows: list[Row] = []
        self._menu_row: Row | None = None
        self._bars_timer: threading.Timer | None = None
        self._stopped = threading.Event()
        if self.versions is None:
            return
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-versions")
        w = window
        w.vs_rows.observe_activate(w.vs_rows_source.activate)
        w.vs_history.observe_activate(w.vs_history_source.activate)
        w.vs_commit.observe(lambda _clicks: self.commit())
        w.vs_update.observe(lambda _clicks: self._act("update"))
        w.vs_send.observe(lambda _clicks: self._act("send"))
        w.vs_menu.on_open(self._menu_items)
        w.vs_menu.on_choice(self._menu_choice)
        window.core.panels.add(PANEL, self.versions.title, self.build_panel, area="right", icon=panel_icons.CHANGES)

    def start(self) -> None:
        if self.versions is not None:
            self.refresh()

    def stop(self) -> None:
        if self.versions is None:
            return
        self._stopped.set()
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        self._worker.shutdown(wait=True, cancel_futures=True)

    def build_panel(self, vb) -> None:
        w = self.w
        vb.shortcuts(
            {"Ctrl+Enter": self.commit},
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.vs_branch),
                        vb.spacer(),
                        *(vb.widget(button) for button in self._buttons()),
                    )
                ),
                vb.widget(w.vs_message),
                vb.widget(w.vs_commit),
                vb.split(
                    [
                        lambda: (
                            vb.tree(w.vs_rows, detail=False, filter=True),
                            vb.when_empty(w.vs_none),
                            vb.context_menu(w.vs_menu),
                        ),
                        lambda: vb.vstack(
                            lambda: (vb.widget(w.vs_history_title), vb.tree(w.vs_history, detail=False))
                        ),
                    ],
                    sizes=[300, 200],
                    vertical=True,
                ),
            ),
        )

    def refresh(self) -> None:
        """What differs, what the open files were committed as, the history: all on the worker."""
        if self.versions is None or self._stopped.is_set():
            return
        if not Trust().trusts(self.versions.root) or not self.versions.available():
            self._show_changes([])
            self._show_history([])
            return
        self._submit(self._read, self._paths_to_read(), then=self._apply)

    def _paths_to_read(self) -> list[str]:
        """The open files whose committed text is read. All of them when the file names no history: nothing then says
        that a commit happened, so their bars would go on showing a text that is no longer the last commit's."""
        if self.versions.declared.history is None:
            return list(self.w._documents)
        return [path for path in self.w._documents if path not in self._heads]

    def opened(self, path: str) -> None:
        """A file just opened: what it was committed as has to be read."""
        if self.versions is not None and path not in self._heads:
            self.refresh()

    def edited(self, path: str) -> None:
        """The bars beside an open file follow what is typed, once the typing pauses."""
        if self.versions is None or path not in self._heads:
            return
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        self._bars_timer = threading.Timer(BARS_DELAY, lambda: self.w._post(lambda: self._show_bars(path)))
        self._bars_timer.daemon = True
        self._bars_timer.start()

    def commit(self) -> None:
        """The changed files the control knows, with the message written above them."""
        message = self.w.vs_message.value.strip()
        paths = paths_to_commit(self._letters.items())
        if not Trust().trusts(self.versions.root):
            self.w.status.value = _OFF
        elif not message:
            self.w.status.value = "Write a commit message first"
            self.w.vs_message.focus()
        elif not paths:
            self.w.status.value = "No changed file to commit"
        else:
            self._act("commit", message, paths, after=self._committed)

    def _committed(self) -> None:
        self.w.vs_message.value = ""

    def _buttons(self) -> list:
        """Update and Send, each only when the file names its command."""
        w, commands = self.w, self.versions.declared.commands
        made = [w.vs_update] if commands.update is not None else []
        return [*made, w.vs_send] if commands.send is not None else made

    def _read(self, paths: list[str]) -> _Seen:  # worker thread
        return _Seen(
            self.versions.changes(),
            {path: self.versions.text(path) for path in paths},
            self.versions.history(),
            self.versions.branch(),
        )

    def _apply(self, future) -> None:
        try:
            seen = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"{self.versions.title}: {error}"
            return
        if seen.history[:1] != self._last:  # committed or updated, here or in a terminal: the open files are read anew
            self._last = seen.history[:1]
            if self._heads:
                self._heads.clear()
                self.refresh()
                return
        self._heads.update(seen.heads)
        self.w.vs_branch.value = seen.branch
        self._show_changes(seen.changes)
        self._show_history(seen.history)
        for path in self._heads:
            self._show_bars(path)

    def _show_changes(self, changes: list[tuple[str, str]]) -> None:
        w = self.w
        self._letters = dict(changes)
        self._rows = [file_row(path, ("file", path), letter) for path, letter in changes]
        w.vs_none.value = "" if self._rows else self._nothing()
        w.vs_rows_source.show(self._rows, [functools.partial(self._open_diff, path) for path, _letter in changes])
        w.vs_rows.refresh()
        committed = paths_to_commit(changes)
        w.vs_commit.text = f"Commit ({len(committed)})"
        w.vs_commit.primary = bool(committed)  # it stands out once there is something to commit
        if self.w._git.git is None:  # the letters the tree shows are git's when its panel is there too
            w.tree_source.set_letters(dict(changes))
        w.files.refresh()

    def _show_history(self, history: list[Commit]) -> None:
        w = self.w
        w.vs_history_title.value = f"History ({len(history)})" if history else ""
        w.vs_history_source.show(
            [Row(commit.subject, ("commit", commit.sha), _said_of(commit)) for commit in history],
            [functools.partial(self._open_commit, commit) for commit in history],
        )
        w.vs_history.refresh()

    def _nothing(self) -> str:
        """What the panel says when it shows no row."""
        declared = self.versions.declared
        if not Trust().trusts(self.versions.root):
            return _OFF
        if not self.versions.available():
            said = f"{declared.program} is not installed"
            return f"{said}: {declared.install}" if declared.install else said
        return "No changes"

    def _show_bars(self, path: str) -> None:
        """What changed in an open file since the last commit; git does that itself when the folder is its own."""
        document = self.w._documents.get(path)
        if document is not None and path in self._heads and self.w._git.git is None:
            document.set_line_changes(bars(self._heads[path], document.text, self._letters.get(path)))

    def _submit(self, call, *args, then) -> None:
        future = self._worker.submit(call, *args)
        future.add_done_callback(lambda done: self.w._post(lambda: then(done)))

    def _act(self, name: str, *args, after: Callable[[], None] | None = None) -> None:
        """Runs the method `name` of the version control, then looks again."""
        self.w.status.value = f"{self.versions.title}\u2026"
        self._submit(getattr(self.versions, name), *args, then=functools.partial(self._acted, after=after))

    def _acted(self, future, after: Callable[[], None] | None = None) -> None:
        try:
            ok, said = future.result()
        except (RuntimeError, OSError) as error:
            ok, said = False, str(error)
        self.w.status.value = last_line(said) or ("Done" if ok else f"{self.versions.title} failed")
        self._heads.clear()
        if ok and after is not None:
            after()
        self.refresh()

    def _selected_row(self) -> Row | None:
        index = self.w.vs_rows.selected
        return self._rows[index] if index is not None and 0 <= index < len(self._rows) else None

    def _menu_items(self) -> list[str] | None:
        self._menu_row = self._selected_row()  # the rows may be read again while the menu is open
        return None if self._menu_row is None else _menu_of(self._menu_row.letter)

    def _menu_choice(self, label: str) -> None:
        if self._menu_row is None or self._menu_row.target is None:
            return
        path = self._menu_row.target[1]
        acts = {
            "Open diff": lambda: self._open_diff(path),
            "Open file": lambda: self.w.open_file(path),
            "Add": lambda: self._act("add", path),
            "Discard changes\u2026": lambda: self._ask_discard(path),
        }
        act = acts.get(label)
        if act is not None:
            act()

    def _open_diff(self, path: str) -> None:
        """A read-only tab with what changed in the file since the last commit."""
        self._submit(self.versions.diff, path, then=functools.partial(self._show_diff, path))

    def _show_diff(self, path: str, future) -> None:
        try:
            text = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"{self.versions.title}: {error}"
            return
        self.w._git.show_text_diff(path, text or f"No change in {path}")

    def _open_commit(self, commit: Commit) -> None:
        """A tab with what the commit changed."""
        self._submit(self.versions.show, commit.sha, then=functools.partial(self._show_commit, commit))

    def _show_commit(self, commit: Commit, future) -> None:
        try:
            ok, said = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"{self.versions.title}: {error}"
            return
        if not ok:
            self.w.status.value = last_line(said) or f"{self.versions.title} failed"
            return
        self.w._git.show_text_diff(commit.sha, said)

    def _ask_discard(self, path: str) -> None:
        """Asks first, as git's does, once the local history has the file as it is now."""
        self.w._git.hold([path], functools.partial(self._ask_discard_held, path))

    def _ask_discard_held(self, path: str, lost: list[str]) -> None:
        self.w._git.ask(
            f"Discard the changes to {path}? {after_discarding(lost)}", "Discard", lambda: self._act("discard", path)
        )
