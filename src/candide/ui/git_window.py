"""The window's git side: the branch in the status bar, the tree's letters, the Git panel and
its actions, diff tabs, and the changed-line bars beside an open file. Every git call runs on one
worker; what it read is posted back to the logic thread, where the window's fields are set."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import functools
import pathlib
import threading
import webbrowser
from collections.abc import Callable

from candide.core.trust import Trust
from candide.plugins.git import Git, inside_repository
from candide.plugins.git_log import GitLog
from candide.plugins.git_model import line_changes
from candide.plugins.github import GitHub
from candide.plugins.github_model import PrTarget
from candide.ui import panel_icons
from candide.ui.clipboard import copy_text
from candide.ui.git_view import (
    check_look,
    Row,
    branch_summary,
    change_rows,
    letter_tone,
    menu_items,
    row_actions,
    staged_count,
    tree_letters,
)
from candide.ui.log_window import LogSide
from candide.ui.meson_panel import Items

_FETCH_SECONDS = 300.0
_BARS_DELAY = 0.3  # after the last keystroke: one diff per pause, not per key
DIFF = "diff:"
PANEL = "git"
_HISTORY_TAB = 1
TRUST_QUESTION = (
    "Trust this folder? Git runs programs that a repository's own settings name. "
    "Trust it only if you know where it came from."
)
_OFF = "Git is off: activate to trust this folder"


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
    name = key[len(DIFF) :].removeprefix("staged:")
    is_sha = len(name) == 40 and all(c in "0123456789abcdef" for c in name)
    return "Δ " + (name[:7] if is_sha else pathlib.PurePosixPath(name).name)


def _nothing() -> None:
    pass


def target_text(target: PrTarget, base: str) -> str:
    return f"{target.head} → {target.repo}:{base}"


def read_pulls(github: GitHub):
    """The open pull requests; why gh cannot list them; None without a GitHub remote."""
    if not github.on_github():
        return None
    problem = github.problem()
    if problem is not None:
        return problem
    try:
        return github.pull_requests()
    except (RuntimeError, OSError) as error:
        return f"gh: {error}"


def _create(github: GitHub, before, target: PrTarget, title: str, body: str, draft: bool):
    if before is not None:
        try:
            ok, message = before(title)
        except RuntimeError as error:
            ok, message = False, str(error)
        if not ok:
            return ok, message
    return github.create(target, title, body, draft)


class ChangeRows(Items):
    """The Changes tab's rows: a flat Items that keeps the Rows so a row button can act on
    its own row, not the selected one."""

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[Row] = []

    def show(self, rows: list[Row], activations) -> None:
        self._rows = rows
        super().show([row.label for row in rows], activations)

    def note(self, node) -> str:
        return self._rows[node].note

    def icon(self, node) -> str | None:
        row = self._rows[node]
        return row.letter or check_look(row.checks)[0]

    def tone(self, node) -> str | None:
        row = self._rows[node]
        return letter_tone(row.letter) if row.letter else check_look(row.checks)[1]

    def actions(self, node) -> list[str] | None:
        glyphs = [glyph for _label, glyph in row_actions(self._rows[node])]
        return glyphs or None

    def run_action(self, node, index) -> None:
        label, _glyph = row_actions(self._rows[node])[index]
        self.choose(self._rows[node], label)


# What a right-click item does, per row kind: (self, *row.target[1:])
_CHOOSE = {
    "file": {
        "Open diff": lambda s, path, staged: s._open_diff(("file", path, staged)),
        "Open file": lambda s, path, _staged: s.w.open_file(path),
        "Stage": lambda s, path, _staged: s._act_named("stage", path),
        "Unstage": lambda s, path, _staged: s._act_named("unstage", path),
        "Discard changes": lambda s, path, _staged: s._ask_discard(path),
        "Copy path": lambda s, path, _staged: copy_text(path),
        "Show in Files": lambda s, path, _staged: s._show_in_files(path),
    },
    "pr": {
        "Check out": lambda s, number: s._check_out(number),
        "Open in browser": lambda s, number: s._open_in_browser(number),
        "Copy link": lambda s, number: s._copy_link(number),
    },
    "commit": {
        "Open diff": lambda s, sha: s._open_diff(("commit", sha)),
        "Copy hash": lambda s, sha: copy_text(sha),
    },
}


class GitSide:
    """Held by the window, `w`: reads and sets its git_* fields, its tree and open documents.
    In a repository the user has not trusted yet, git never runs: the window asks first."""

    def __init__(self, window, root):
        self.w = window
        self.root = root
        self.repository = inside_repository(root)
        self.git = git_of(root) if self.repository and Trust().trusts(root) else None
        self.github = GitHub(root)
        self._pr_github = self.github  # the folder the pull request form is for
        self._pr_before: Callable[[str], tuple[bool, str]] | None = None
        self._pulls = None  # what read_pulls last gave
        self._target: PrTarget | None = (
            None  # where the pull request being written opens
        )
        self.diffs: dict[str, object] = {}  # diff tab key -> its read-only document
        self._heads: dict[str, str | None] = {}
        self._letters: dict[str, str] = {}
        self._rows: list[Row] = []
        self._discard_path: str | None = None
        self._bars_timer: threading.Timer | None = None
        self._stopped = threading.Event()
        window.git_rows_source.choose = self._choose
        if not self.repository:
            return
        self._worker = concurrent.futures.ThreadPoolExecutor(
            1, thread_name_prefix="candide-git"
        )
        self.log = LogSide(window, self)
        window.core.panels.add(PANEL, "Git", self.build_panel, area="right", icon=panel_icons.CHANGES)
        for button, name in (
            (window.git_fetch, "fetch"),
            (window.git_pull, "pull"),
            (window.git_push, "push"),
        ):
            button.observe(lambda _clicks, name=name: self._act_named(name))
        window.git_branches.observe(lambda _clicks: self.log.pick_branch())
        window.git_more.on_choice(self._more_choice)
        window.git_commit.observe(lambda _clicks: self._commit())
        window.pr_base.observe(lambda _base: self._show_target_text())
        window.pr_create.observe(lambda _clicks: self._create_pull_request())
        window.pr_cancel.observe(
            lambda _clicks: setattr(window.pr_popup, "open", False)
        )
        window.trust_yes.observe(lambda _clicks: self._trusted())
        window.trust_no.observe(
            lambda _clicks: setattr(window.trust_popup, "open", False)
        )
        window.git_menu.on_open(self._menu_items)
        window.git_menu.on_choice(self._menu_choice)
        window.discard_yes.observe(lambda _clicks: self._discard())
        window.discard_no.observe(
            lambda _clicks: setattr(window.discard_popup, "open", False)
        )

    def start(self) -> None:
        if self.git is not None:
            threading.Thread(
                target=self._fetch_now_and_then, name="candide-fetch", daemon=True
            ).start()
            self.refresh()
        elif self.repository:
            self._rows = [Row(_OFF, None)]
            self.w.git_rows_source.show([Row(_OFF, None)], [self._ask])
            self._ask()

    def build_trust(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.trust_text),
                vb.hstack(
                    lambda: (vb.spacer(), vb.widget(w.trust_no), vb.widget(w.trust_yes))
                ),
            )
        )

    def build_pull_request(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.pr_target),
                vb.visible_if(w.pr_files_show, lambda: vb.widget(w.pr_files)),
                vb.form(
                    lambda: (
                        vb.form_row("Title", w.pr_title),
                        vb.form_row("Into branch", w.pr_base),
                        vb.form_row("Description", w.pr_body),
                        vb.form_row("", w.pr_draft),
                    )
                ),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.pr_cancel),
                        vb.widget(w.pr_create),
                    )
                ),
            )
        )

    def _ask(self) -> None:
        self.w.trust_popup.open = True

    def _trusted(self) -> None:
        self.w.trust_popup.open = False
        Trust().trust(self.root)
        self.git = git_of(self.root)
        if self.git is None:
            self.w.status.value = "git is not installed"
            return
        if not self.w.reopen():
            self.start()
            if self.w.may_reopen:
                self.w.status.value = "Open this folder again to get agents and GitHub"

    def stop(self) -> None:
        self._stopped.set()
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        if self.repository:
            self._worker.shutdown(wait=True, cancel_futures=True)

    def build_panel(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.git_branches),
                        vb.spacer(),
                        vb.widget(w.git_fetch),
                        vb.widget(w.git_pull),
                        vb.widget(w.git_push),
                        vb.widget(w.git_more),
                    )
                ),
                vb.tabs(w.git_kind, [("Changes", self._build_changes), ("History", self.log.build)]),
            )
        )

    def _build_changes(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.git_message),
                vb.widget(w.git_commit),
                vb.tree(w.git_rows, detail=False, filter=True),
                vb.context_menu(w.git_menu),
            )
        )

    def show_history(self) -> None:
        self.w.git_kind.value = _HISTORY_TAB
        self.w._reveal_panel(PANEL)

    def build_branch(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.log_branch_title), vb.widget(self.w.log_branch_name)))

    def build_discard(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.discard_text),
                vb.hstack(
                    lambda: (
                        vb.spacer(),
                        vb.widget(w.discard_no),
                        vb.widget(w.discard_yes),
                    )
                ),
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
        self._bars_timer = threading.Timer(
            _BARS_DELAY, lambda: self.w._post(lambda: self._show_bars(path))
        )
        self._bars_timer.daemon = True
        self._bars_timer.start()

    def _submit(self, call, *args, then) -> None:
        future = self._worker.submit(call, *args)
        future.add_done_callback(lambda done: self.w._post(lambda: then(done)))

    def _fetch_now_and_then(self) -> None:
        # The upstream's new commits show in Incoming without anyone pressing Fetch.
        # The open pull requests are read along, as they change on GitHub too.
        while not self._stopped.is_set():
            self.git.fetch()
            pulls = read_pulls(self.github)
            self.w._post(lambda pulls=pulls: self._show_pulls(pulls))
            self._stopped.wait(_FETCH_SECONDS)

    def _show_pulls(self, pulls) -> None:
        self._pulls = pulls
        self.refresh()

    def _reread_pulls(self) -> None:
        self._submit(
            read_pulls, self.github, then=lambda done: self._show_pulls(done.result())
        )

    def _read(self, paths: list[str]):
        heads = {path: self.git.head_text(path) for path in paths}
        return self.git.status(), self.git.incoming(), heads, GitLog(self.git).heads()

    def _apply(self, future) -> None:
        w = self.w
        try:
            status, incoming, heads, refs = future.result()
        except (
            RuntimeError,
            OSError,
        ) as error:  # a broken repository: say so, keep the last state
            w.status.value = f"git: {error}"
            return
        w.git_branch.value = branch_summary(status)
        w.git_branches.text = f"{w.git_branch.value} \u25be"
        self._letters = tree_letters(status)
        w.tree_source.set_letters(self._letters)
        w.files.refresh()
        self._rows = change_rows(status, incoming, self._pulls)
        w.git_rows_source.show(
            self._rows,
            [
                functools.partial(self._open_diff, row.target)
                if row.target and row.target[0] != "pr"
                else _nothing
                for row in self._rows
            ],
        )
        n = staged_count(status)
        w.git_commit.text = f"Commit ({n} staged)" if n else "Commit"
        w.git_commit.primary = n > 0  # stands out once there is something to commit
        w.git_rows.refresh()
        self._heads.update(heads)
        self.log.heads(refs, self.git)
        for path in heads:
            self._show_bars(path)
        if w._pulls is not None:
            w._pulls.changed()

    def _act_named(self, name: str, *args, then=None) -> None:
        if self.git is None:
            self.w.status.value = "Trust this folder first"
            return
        self._act(getattr(self.git, name), *args, then=then)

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

    def _selected_row(self) -> Row | None:
        index = self.w.git_rows.selected
        return (
            self._rows[index]
            if index is not None and 0 <= index < len(self._rows)
            else None
        )

    def _check_out(self, number: int) -> None:
        if self.git is not None:
            self._act(self.github.checkout, number, then=self._reread_pulls)

    def _menu_items(self) -> list[str] | None:
        row = self._selected_row()
        return None if row is None else menu_items(row)

    def _choose(self, row: Row | None, label: str) -> None:
        """One dispatch for a row's menu item and its button: `row` is the row acted on."""
        if label == "Stage all":
            self._act_named("stage_all")
            return
        if label == "Unstage all":
            self._act_named("unstage_all")
            return
        if label in ("Review changes", "Review branch"):
            self.w._review_own(label.removeprefix("Review "))
            return
        if label == "New pull request…":
            self._new_pull_request()
            return
        if row is None or row.target is None:
            return
        action = _CHOOSE.get(row.target[0], {}).get(label)
        if action is None:
            return
        action(self, *row.target[1:])

    def _menu_choice(self, label: str) -> None:
        self._choose(self._selected_row(), label)

    def _more_choice(self, label: str) -> None:
        self._choose(None, label)

    def _open_in_browser(self, number: int) -> None:
        link = self.github.pr_link(number)
        if link:
            webbrowser.open(link)
        else:
            self.w.status.value = "No GitHub remote found"

    def _copy_link(self, number: int) -> None:
        link = self.github.pr_link(number)
        if link:
            copy_text(link)
        else:
            self.w.status.value = "No GitHub remote found"

    def _show_in_files(self, path: str) -> None:
        node = self.w.tree_source.id_of(path)
        if node is not None:
            self.w._reveal_panel("files")
            self.w.files.reveal(node)

    def _ask_discard(self, path: str) -> None:
        self._discard_path = path
        self.w.discard_text.value = (
            f"Discard the changes to {path}? This cannot be undone."
        )
        self.w.discard_popup.open = True

    def _discard(self) -> None:
        self.w.discard_popup.open = False
        if self._discard_path is not None:
            self._act_named("discard", self._discard_path)
            self._discard_path = None

    def _new_pull_request(self) -> None:
        if self.git is None:
            self.w.status.value = "Trust this folder first"
            return
        self.new_pull_request(self.github)

    def new_pull_request(
        self,
        github: GitHub,
        title: str | None = None,
        body: str | None = None,
        before: Callable[[str], tuple[bool, str]] | None = None,
        files: str = "",
    ) -> None:
        """The form, for the branch checked out in `github`'s folder. `before(title)` runs first
        when it is sent (None: nothing); a None title or body leaves what the form had. `files` tells what it publishes."""
        self.w.pr_files.value, self.w.pr_files_show.value = files, bool(files)
        self._pr_github, self._pr_before = github, before
        self.w.pr_base.value = ""  # the default branch, once it is known
        if title is not None:
            self.w.pr_title.value = title
        if body is not None:
            self.w.pr_body.value = body
        self._target = None
        self.w.pr_target.value = "Finding where it opens…"
        self.w.pr_popup.open = True
        self._submit(self._find_target, then=self._found_target)

    def _find_target(self) -> PrTarget | str:
        try:
            return self._pr_github.target(self._base())
        except (RuntimeError, OSError) as error:
            return str(error)

    def _found_target(self, future) -> None:
        found = future.result()
        if isinstance(found, str):
            self.w.pr_target.value = found
            return
        self._target = found
        if not self._base():
            self.w.pr_base.value = found.base
        self._show_target_text()

    def _base(self) -> str:
        return self.w.pr_base.value.strip()

    def _show_target_text(self) -> None:
        if self._target is not None:
            self.w.pr_target.value = target_text(self._target, self._base() or self._target.base)

    def _create_pull_request(self) -> None:
        w = self.w
        title = w.pr_title.value.strip()
        if self._target is None:
            w.status.value = "Not known yet where the pull request opens"
        elif not title:
            w.status.value = "Write a title first"
        else:
            base = self._base() or self._target.base
            target = dataclasses.replace(
                self._target, base=base, summary=target_text(self._target, base)
            )
            w.pr_popup.open = False
            self._act(
                functools.partial(_create, self._pr_github, self._pr_before),
                target,
                title,
                w.pr_body.value,
                w.pr_draft.value,
                then=self._reread_pulls,
            )

    def _commit(self) -> None:
        message = self.w.git_message.value.strip()
        if not message:
            self.w.status.value = "Write a commit message first"
            return
        self._act_named(
            "commit", message, then=lambda: setattr(self.w.git_message, "value", "")
        )

    def _open_diff(self, target: tuple) -> None:
        if target[0] == "file":
            _kind, path, staged = target
            key = f"{DIFF}staged:{path}" if staged else f"{DIFF}{path}"
            read = functools.partial(self.git.diff, path, staged)
        else:
            key, read = (
                f"{DIFF}{target[1]}",
                functools.partial(self.git.show, target[1]),
            )
        self._submit(read, then=functools.partial(self._show_diff, key))

    def show_diff(self, name: str, read: Callable[[], str]) -> None:
        """A diff tab named `name` with what `read` gives, on the worker."""
        self._submit(read, then=functools.partial(self._show_diff, DIFF + name))

    def _show_diff(self, key: str, future) -> None:
        w = self.w
        try:
            text = future.result()
        except (RuntimeError, OSError) as error:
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
            document.set_line_changes(
                bars(self._heads[path], document.text, self._letters.get(path))
            )
