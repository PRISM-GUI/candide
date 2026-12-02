"""The window's git side: the branch in the status bar, the tree's letters, the Changes panel and
its actions, diff tabs, and the changed-line bars beside an open file. Every git call runs on one
worker; what it read is posted back to the logic thread, where the window's fields are set."""

from __future__ import annotations

import concurrent.futures
import functools
import pathlib
import threading

from candide.plugins.git import Git
from candide.plugins.git_model import line_changes
from candide.ui.git_view import Row, branch_summary, change_rows, tree_letters

_FETCH_SECONDS = 300.0
_BARS_DELAY = 0.3  # after the last keystroke: one diff per pause, not per key
DIFF = "diff:"


def git_of(root) -> Git | None:
    git = Git(root)
    return git if git.available() else None


def bars(head: str | None, text: str, letter: str | None) -> list[tuple[int, int, str]]:
    """The gutter's bars for `text` against its HEAD version; a new file is all added."""
    if head is None and letter not in ("?", "A"):
        return []  # not in git at all (ignored)
    return [(c.first, c.count, c.kind) for c in line_changes(head or "", text)]


def last_line(output: str) -> str:
    lines = output.strip().splitlines()
    return lines[-1] if lines else ""


def tab_title(key: str) -> str:
    """A file's name; a diff's is its file's, or its commit's short sha, after a delta."""
    if not key.startswith(DIFF):
        return pathlib.PurePosixPath(key).name
    name = key[len(DIFF):].removeprefix("staged:")
    is_sha = len(name) == 40 and all(c in "0123456789abcdef" for c in name)
    return "Δ " + (name[:7] if is_sha else pathlib.PurePosixPath(name).name)


def _nothing() -> None:
    pass


class GitSide:
    """Held by the window, `w`: reads and sets its git_* fields, its tree and open documents."""

    def __init__(self, window, git: Git | None):
        self.w = window
        self.git = git
        self.diffs: dict[str, object] = {}  # diff tab key -> its read-only document
        self._heads: dict[str, str | None] = {}
        self._letters: dict[str, str] = {}
        self._rows: list[Row] = []
        self._bars_timer: threading.Timer | None = None
        self._stopped = threading.Event()
        if git is None:
            return
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-git")
        window.core.panels.add("changes", "Changes", self.build_panel, area="right")
        for button, action in (
            (window.git_fetch, git.fetch),
            (window.git_pull, git.pull),
            (window.git_push, git.push),
            (window.git_stage_all, git.stage_all),
        ):
            button.observe(lambda _clicks, action=action: self._act(action))
        window.git_stage.observe(lambda _clicks: self._on_selected_file(git.stage))
        window.git_unstage.observe(lambda _clicks: self._on_selected_file(git.unstage))
        window.git_commit.observe(lambda _clicks: self._commit())

    def start(self) -> None:
        if self.git is None:
            return
        threading.Thread(target=self._fetch_now_and_then, name="candide-fetch", daemon=True).start()
        self.refresh()

    def stop(self) -> None:
        self._stopped.set()
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        if self.git is not None:
            self._worker.shutdown(wait=True, cancel_futures=True)

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.git_message),
                vb.hstack(w.git_commit, w.git_pull, w.git_push, w.git_fetch),
                vb.hstack(w.git_stage, w.git_unstage, w.git_stage_all),
                vb.tree(w.git_rows, detail=False),
            )
        )

    def refresh(self) -> None:
        # simplify: every trigger reads the whole status again, queued on the one worker. Coalesce
        # when a burst of workspace changes makes the queue visible.
        if self.git is None or self._stopped.is_set():
            return
        self._submit(self._read, list(self.w._documents), then=self._apply)

    def opened(self, path: str) -> None:
        if self.git is not None and path not in self._heads:
            self.refresh()

    def edited(self, path: str) -> None:
        if path not in self._heads:
            return
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        self._bars_timer = threading.Timer(_BARS_DELAY, lambda: self.w._post(lambda: self._show_bars(path)))
        self._bars_timer.daemon = True
        self._bars_timer.start()

    def _submit(self, call, *args, then) -> None:
        future = self._worker.submit(call, *args)
        future.add_done_callback(lambda done: self.w._post(lambda: then(done)))

    def _fetch_now_and_then(self) -> None:
        # The upstream's new commits show in Incoming without anyone pressing Fetch.
        while not self._stopped.is_set():
            ok, _output = self.git.fetch()
            if ok:
                self.w._post(self.refresh)
            self._stopped.wait(_FETCH_SECONDS)

    def _read(self, paths: list[str]):
        heads = {path: self.git.head_text(path) for path in paths}
        return self.git.status(), self.git.incoming(), heads

    def _apply(self, future) -> None:
        w = self.w
        try:
            status, incoming, heads = future.result()
        except (RuntimeError, OSError) as error:  # a broken repository: say so, keep the last state
            w.status.value = f"git: {error}"
            return
        w.git_branch.value = branch_summary(status)
        self._letters = tree_letters(status)
        w.tree_source.set_letters(self._letters)
        w.files.refresh()
        self._rows = change_rows(status, incoming)
        w.git_rows_source.show(
            [row.label for row in self._rows],
            [functools.partial(self._open_diff, row.target) if row.target else _nothing for row in self._rows],
        )
        w.git_rows.refresh()
        self._heads.update(heads)
        for path in heads:
            self._show_bars(path)

    def _act(self, action, *args, then=None) -> None:
        self.w.status.value = "git…"
        self._submit(action, *args, then=functools.partial(self._acted, then=then))

    def _acted(self, future, then) -> None:
        try:
            ok, output = future.result()
        except OSError as error:
            ok, output = False, str(error)
        self.w.status.value = last_line(output) or ("Done" if ok else "git failed")
        if ok and then is not None:
            then()
        self.refresh()

    def _on_selected_file(self, action) -> None:
        index = self.w.git_rows.selected
        row = self._rows[index] if index is not None and 0 <= index < len(self._rows) else None
        if row is None or row.target is None or row.target[0] != "file":
            self.w.status.value = "Select a file in Changes first"
            return
        self._act(action, row.target[1])

    def _commit(self) -> None:
        message = self.w.git_message.value.strip()
        if not message:
            self.w.status.value = "Write a commit message first"
            return
        self._act(self.git.commit, message, then=lambda: setattr(self.w.git_message, "value", ""))

    def _open_diff(self, target: tuple) -> None:
        if target[0] == "file":
            _kind, path, staged = target
            key = f"{DIFF}staged:{path}" if staged else f"{DIFF}{path}"
            read = functools.partial(self.git.diff, path, staged)
        else:
            key, read = f"{DIFF}{target[1]}", functools.partial(self.git.show, target[1])
        self._submit(read, then=functools.partial(self._show_diff, key))

    def _show_diff(self, key: str, future) -> None:
        w = self.w
        try:
            text = future.result()
        except OSError as error:
            w.status.value = f"git: {error}"
            return
        document = self.diffs.get(key)
        if document is None:
            document = self.diffs[key] = w.new_document(text)
            document.set_language("diff")
        else:
            document.set_text(text)
        if key in w.open_files.to_list():
            w.current_file.value = key
        else:
            w.open_files.push(key)

    def _show_bars(self, path: str) -> None:
        document = self.w._documents.get(path)
        if document is not None and path in self._heads:
            document.set_line_changes(bars(self._heads[path], document.text, self._letters.get(path)))
