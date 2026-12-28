"""The window's git side: the branch in the status bar, the tree's letters, the Git panel and
its actions, diff tabs, and the changed-line bars beside an open file. Every git call runs on one
worker; what it read is posted back to the logic thread, where the window's fields are set."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import functools
import pathlib
import sqlite3
import threading
import time
from collections.abc import Callable
from typing import NamedTuple

from candide.core.build_system import TOOLCHAINS, build_system, title_of
from candide.core.file_moves import moved
from candide.core.notebook import Notebook
from candide.core.notebook_merge import Kept
from candide.core.trust import Trust
from candide.plugins.git import Git, inside_repository
from candide.plugins.git_log import GitLog
from candide.plugins.git_model import Commit, GitStatus, line_changes
from candide.plugins.git_ongoing import GitOngoing, Ongoing
from candide.plugins.git_stash import Aside, GitStash
from candide.plugins.git_submodules import Submodules
from candide.plugins.git_undo import KEEP, GitUndo
from candide.plugins.github import GitHub
from candide.plugins.github_model import PrTarget, goes_nowhere
from candide.plugins.run import RUN_CHANNEL
from candide.ui import panel_icons
from candide.ui.asides_side import SET_ASIDE, AsidesSide
from candide.ui.authors_margin import AuthorsMargin
from candide.ui.blame_side import BlameSide
from candide.ui.branch_names import PUSH_TAGS
from candide.ui.branches_side import BranchesSide
from candide.ui.clipboard import copy_text
from candide.ui.commit_box import CommitBox
from candide.ui.conflicts_side import ConflictsSide
from candide.ui.diff_parts import DiffParts, Shown, read_shown
from candide.ui.git_view import (
    DIFF,
    DIFF_LANGUAGE,
    Row,
    after_discarding,
    branch_summary,
    change_rows,
    files_to_stage,
    letter_tone,
    menu_items,
    row_actions,
    staged_files,
    tree_letters,
)
from candide.ui.log_window import LogSide
from candide.ui.meson_panel import Items
from candide.ui.submodules_offer import SubmodulesOffer

_FETCH_SECONDS = 300.0
_BARS_DELAY = 0.3  # after the last keystroke: one diff per pause, not per key
PANEL = "git"
_HISTORY_TAB = 1
TAKE_LAST_BACK = "Take back: "
_REVIEWS = ["Review changes", "Review branch"]  # in the Git menu too
_MORE = [*_REVIEWS, "Stage all", "Unstage all"]
_OFF = "Git is off: activate to trust this folder"


def trust_question(builds: str | None) -> str:
    """`builds`: the build system, which may run what the project brings as soon as it looks at it."""
    first = f" {title_of(builds)} runs programs that a project brings as soon as it looks at it." if builds in TOOLCHAINS else ""
    return (
        "Trust this folder? It turns on git, GitHub, the agents and the language servers. These, builds and tests may run programs that the project names."
        f"{first} Trust it only if you know where it came from."
    )


def git_of(root) -> Git | None:
    git = Git(root)
    return git if git.available() else None


def bars(head: str | None, text: str, letter: str | None) -> list[tuple[int, int, str]]:
    """The gutter's bars for `text` against its HEAD version; a new file is all added."""
    if head is None and letter not in ("?", "A"):
        return []  # not in git at all (ignored)
    return [(c.first, c.count, c.kind) for c in line_changes(head or "", text)]


_NOTHING_TO_COMMIT = ("nothing to commit", "nothing added to commit", "no changes added to commit")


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


def _hold(keeper, git: Git | None, paths: list[str]) -> list[str]:  # worker thread
    others = git.elsewhere("HEAD") if git is not None else []
    try:
        return (keeper.keep(paths).result() if keeper is not None else paths) + others
    except (RuntimeError, OSError, sqlite3.Error):
        return paths + others


def _nothing() -> None:
    pass


def target_text(target: PrTarget, base: str) -> str:
    return f"{target.head} → {target.repo}:{base}"


def _create(github: GitHub, before, target: PrTarget, title: str, body: str, draft: bool):
    if before is not None:
        try:
            ok, message = before(title)
        except RuntimeError as error:
            ok, message = False, str(error)
        if not ok:
            return ok, message
    return github.create(target, title, body, draft)


class _Seen(NamedTuple):
    """What the worker read of the repository."""

    status: GitStatus
    incoming: list[Commit]
    heads: dict[str, str | None]  # the open files as committed
    refs: str
    diffs: dict[str, Shown]
    ongoing: Ongoing | None
    asides: list[Aside]
    submodules: Submodules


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
        return self._rows[node].letter or None

    def tone(self, node) -> str | None:
        return letter_tone(self._rows[node].letter)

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
        self._pr_filled = ("", "")  # the title and the text the form wrote by itself
        self._target: PrTarget | None = (
            None  # where the pull request being written opens
        )
        self.diffs: dict[str, object] = {}  # diff tab key -> its read-only document
        self._heads: dict[str, str | None] = {}
        self._letters: dict[str, str] = {}
        self.changed: list[str] = []  # the files that differ from the last commit
        self.branch = ""  # the one checked out
        self._rows: list[Row] = []
        self._if_yes: Callable[[], None] = _nothing  # what the question asked is about
        self._bars_timer: threading.Timer | None = None
        self._stopped = threading.Event()
        window.git_rows_source.choose = self._choose
        window.git_rows.observe_activate(window.git_rows_source.activate)
        window.trust_text.value = trust_question(build_system(window.core))
        window.trust_yes.observe(lambda _clicks: self._trusted())
        window.trust_no.observe(lambda _clicks: setattr(window.trust_popup, "open", False))
        self.submodules = SubmodulesOffer(window, self)
        if not self.repository:
            return
        self._ongoing = GitOngoing(Git(root))
        self._undo = GitUndo()
        self._worker = concurrent.futures.ThreadPoolExecutor(
            1, thread_name_prefix="candide-git"
        )
        self.log = LogSide(window, self)
        self.parts = DiffParts(window, self)
        self.box = CommitBox(window, self)
        self.conflicts = ConflictsSide(window, self)
        window.core.panels.add(PANEL, "Git", self.build_panel, area="right", icon=panel_icons.CHANGES)
        self.branches = BranchesSide(window, self)
        self.asides = AsidesSide(window, self)
        self.blame = BlameSide(window, self)
        self.authors = AuthorsMargin(window, self)
        window.git_fetch.observe(lambda _clicks: self._act_named("fetch"))
        window.git_more.on_choice(self._more_choice)
        window.git_commit.observe(lambda _clicks: self.box.commit())
        self.show_more()
        window.pr_base.observe(lambda _base: self._show_target_text())
        window.pr_create.observe(lambda _clicks: self._create_pull_request())
        window.pr_cancel.observe(
            lambda _clicks: setattr(window.pr_popup, "open", False)
        )
        self._menu_row: Row | None = None
        window.gt_menu.on_open(self._menu_items)
        window.gt_menu.on_choice(self._menu_choice)
        window.discard_yes.observe(lambda _clicks: self._said_yes())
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
            self.w.git_rows_source.show([Row(_OFF, None)], [self.ask_trust])
            self.ask_trust()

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

    def ask_trust(self) -> None:
        self.w.trust_popup.open = True

    def _trusted(self) -> None:
        self.w.trust_popup.open = False
        Trust().trust(self.root)
        self.git = git_of(self.root) if self.repository else None
        if self.repository and self.git is None:
            self.w.status.value = "git is not installed"
            return
        if not self.w.reopen():
            self.start()
            self.w._start.project.refresh()
            self.w.offer_reopen()

    def stop(self) -> None:
        self._stopped.set()
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        if self.repository:
            self.blame.stop()
            self.authors.stop()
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
        vb.shortcuts(
            {"Ctrl+Enter": self.box.commit},
            lambda: (
                self.conflicts.build(vb),
                vb.widget(w.git_message),
                vb.widget(w.git_commit),
                vb.tree(w.git_rows, detail=False, filter=True),
                vb.when_empty(w.git_none),
                vb.context_menu(w.gt_menu),
            )
        )

    def show_history(self) -> None:
        self.w.git_kind.value = _HISTORY_TAB
        self.w._reveal_panel(PANEL)

    def history_shown(self) -> bool:
        return self.w.git_kind.value == _HISTORY_TAB

    def build_branch(self, vb) -> None:
        vb.vstack(lambda: (vb.widget(self.w.log_branch_title), vb.widget(self.w.log_branch_name)))

    def build_commit_message(self, vb) -> None:
        if self.repository:
            self.log.build_message(vb)

    def build_aside(self, vb) -> None:
        if self.repository:
            self.asides.build(vb)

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
        self._submit(self._read, list(self.w._documents), self.parts.tabs(), then=self._apply)

    def opened(self, path: str) -> None:
        if self.git is not None and path not in self._heads:
            self.refresh()

    def shown(self, path: str | None) -> None:
        if self.repository:
            self.authors.look(path)

    def settings_changed(self) -> None:
        if self.repository:
            self.authors.settings_changed()

    def edited(self, path: str) -> None:
        if self.repository:
            self.conflicts.edited(path)
            if path == self.w._path:
                self.blame.caret_moved(path)
        if path not in self._heads:
            return
        if self._bars_timer is not None:
            self._bars_timer.cancel()
        self._bars_timer = threading.Timer(
            _BARS_DELAY, lambda: self.w._post(lambda: self._show_bars(path))
        )
        self._bars_timer.daemon = True
        self._bars_timer.start()

    def caret_moved(self, path: str | None) -> None:
        if self.repository:
            self.blame.caret_moved(path)

    def _submit(self, call, *args, then) -> None:
        future = self._worker.submit(call, *args)
        future.add_done_callback(lambda done: self.w._post(lambda: then(done)))

    def _fetch_now_and_then(self) -> None:
        # The upstream's new commits show in Incoming without anyone pressing Fetch.
        while not self._stopped.is_set():
            self.git.fetch()
            self.w._post(self.refresh)
            self._stopped.wait(_FETCH_SECONDS)

    def _reread_pulls(self) -> None:
        if self.w._github is not None:
            self.w._github.refresh()

    def _read(self, paths: list[str], diffs: dict[str, Shown]) -> _Seen:
        status = self.git.status()
        return _Seen(
            status,
            self.git.incoming(),
            {path: self.git.head_text(path) for path in paths},
            GitLog(self.git).heads(),
            {key: read_shown(self.git, each.path, each.staged, each) for key, each in diffs.items()},
            self._ongoing.now(status.branch, status.upstream),
            GitStash(self.git).list(),
            self.submodules.read(),
        )

    def _apply(self, future) -> None:
        w = self.w
        try:
            seen = future.result()
        except (
            RuntimeError,
            OSError,
        ) as error:  # a broken repository: say so, keep the last state
            w.status.value = f"git: {error}"
            return
        status = seen.status
        if seen.ongoing is not None:  # a rebase works on no branch: the status has none
            status = dataclasses.replace(status, branch=seen.ongoing.branch)
        self.branch = status.branch
        w.git_branch.value = branch_summary(status)
        w.git_branches.text = f"{w.git_branch.value} \u25be"
        self._letters = tree_letters(status)
        self.changed = [change.path for change in status.files]
        if self.changed:
            w._commit_checks.look()
        w.tree_source.set_letters(self._letters)
        w.files.refresh()
        self.conflicts.now(seen.ongoing, status)
        self._rows = change_rows(status, seen.incoming, self.conflicts.sides, seen.asides, time.time())
        w.git_none.value = "No changes"  # not before git was asked
        self.submodules.now(seen.submodules)
        self.asides.now(sum(change.kind == "untracked" for change in status.files))
        w.git_rows_source.show(
            self._rows,
            [
                functools.partial(self._open_row, row.target)
                if row.target
                else _nothing
                for row in self._rows
            ],
        )
        self.box.show(staged_files(status), files_to_stage(status))
        w.git_rows.refresh()
        self._heads.update(seen.heads)
        self.log.heads(seen.refs, self.git)
        self.blame.caret_moved(w._path)  # a commit may have taken the line
        self.authors.look(w._path)
        self.parts.read_again(seen.diffs)
        for path in seen.heads:
            self._show_bars(path)
        if w._pulls is not None:
            w._pulls.changed()

    def _act_named(self, name: str, *args, then=None, of=None, refused=None, undo: tuple[str, str] | None = None) -> None:
        """The method `name` of git, or of what `of` makes with it. `refused(output)` when it could not. `undo`: how the "…"
        menu names what was done, to take it back, and the kind of reset that does."""
        if self.git is None:
            self.w.status.value = "Trust this folder first"
            return
        action = getattr(of(self.git) if of else self.git, name)
        if undo is not None:
            action = functools.partial(self._undo.doing, self.git, *undo, action)
        self._act(action, *args, then=then, refused=refused)

    def read(self, call: Callable[[Git], object], then) -> None:
        """`then(future)` with what `call(git)` found."""
        if self.git is None:
            self.w.status.value = "Trust this folder first"
        else:
            self._submit(call, self.git, then=then)

    def _act(self, action, *args, then=None, refused=None) -> None:
        self.w.status.value = "git…"
        self._submit(action, *args, then=functools.partial(self._acted, then=then, refused=refused))

    def _acted(self, future, then=None, refused=None) -> None:
        try:
            ok, output = future.result()
        except (RuntimeError, OSError) as error:
            ok, output = False, str(error)
        self.w.status.value = last_line(output) or ("Done" if ok else "git failed")
        self.show_more()
        if ok and then is not None:
            then()
        if not ok and refused is not None:
            refused(output)
        self.refresh()

    def commit_refused(self, output: str) -> None:
        """A commit that the project's hooks refused: all they said goes to the Run panel, and what they found to the Problems.
        What is one line, or says that there is nothing to commit, stays in the status bar."""
        checks = self.w.core.commit_checks
        said = [line for line in output.split("\n") if line.strip()]
        if checks is None or len(said) < 2 or last_line(output).startswith(_NOTHING_TO_COMMIT):
            return
        run = self.w.core.output.start("git commit", RUN_CHANNEL, self.root)
        self.w.core.output.write(run, said)
        self.w.core.output.finish(run, "Not committed")  # not a program that failed: the panel with what was found opens
        self.w.status.value = f"Not committed: {checks.told(output)}"
        self.w._post(self.w._commit_checks.show_problems)  # after the Run panel, which what is written there opens

    def _selected_row(self) -> Row | None:
        index = self.w.git_rows.selected
        return (
            self._rows[index]
            if index is not None and 0 <= index < len(self._rows)
            else None
        )

    def check_out(self, number: int) -> None:
        if self.git is not None:
            self._act(self.github.checkout, number, then=self._reread_pulls)

    def _menu_items(self) -> list[str] | None:
        self._menu_row = self._selected_row()  # the rows may be read again while the menu is open
        return None if self._menu_row is None else menu_items(self._menu_row)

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
        if row is None or row.target is None:
            return
        if row.target[0] == "conflict":
            self.conflicts.choose(label, *row.target[1:])
            return
        if row.target[0] == "aside":
            self.asides.choose(label, *row.target[1:])
            return
        action = _CHOOSE.get(row.target[0], {}).get(label)
        if action is None:
            return
        action(self, *row.target[1:])

    def _menu_choice(self, label: str) -> None:
        self._choose(self._menu_row, label)

    def show_more(self) -> None:
        last = self._undo.last
        take_back = [f"{TAKE_LAST_BACK}{last.words}", "-"] if last is not None else []
        self.w.git_more.items = [*take_back, *_MORE, "-", *self.box.items(), SET_ASIDE, PUSH_TAGS]

    def propose_message(self, message: str) -> str:
        """Put a commit message in the Git pane, for the user to read, change and commit: what they typed there themselves stays.
        For when they ask for a message. It commits nothing."""
        return self.box.propose(message) if self.repository else "This folder is not in a git repository"

    def _take_last_back(self) -> None:
        last = self._undo.last
        if last is None or self.git is None:
            return
        if last.how == KEEP and self.w._modified:
            self.w.status.value = f"Save {min(self.w._modified)} first"
        else:
            self._act(self._undo.take_back, self.git, last)

    def _more_choice(self, label: str) -> None:
        if label in self.box.items():
            self.box.choose(label)
        elif label == SET_ASIDE:
            self.asides.ask()
        elif label.startswith(TAKE_LAST_BACK):
            self._take_last_back()
        elif label == PUSH_TAGS:
            self.branches.names.push_all()
        else:
            self._choose(None, label)

    def actions(self) -> list[tuple[str, Callable[[], None]]]:
        """What its buttons and its … menu do, for the palette."""
        if self.git is None:
            return []
        buttons = [("Commit…", self._write_message), ("Fetch", lambda: self._act_named("fetch")), ("Pull", self.branches.pull), ("Push", self.branches.push)]
        more = [(label, functools.partial(self._more_choice, label)) for label in self.w.git_more.items if label not in ("-", *_REVIEWS)]
        return [(f"Git: {label}", act) for label, act in (*buttons, *more)]

    def _write_message(self) -> None:
        self.w._reveal_panel("git")
        self.w.git_kind.value = 0
        self.w.git_message.focus()

    def _show_in_files(self, path: str) -> None:
        node = self.w.tree_source.id_of(path)
        if node is not None:
            self.w._reveal_panel("files")
            self.w.files.reveal(node)

    def ask(self, question: str, yes: str, act: Callable[[], None]) -> None:
        """A question in a popup: `act()` if the user clicks `yes`."""
        self._if_yes = act
        self.w.discard_text.value = question
        self.w.discard_yes.text = yes
        self.w.discard_popup.open = True

    def _said_yes(self) -> None:
        self.w.discard_popup.open = False
        act, self._if_yes = self._if_yes, _nothing
        act()

    def hold(self, paths: list[str], then: Callable[[list[str]], None], everywhere: bool = False) -> None:
        """The local history gets the files as they are, before something takes lines from them. `then` has those it
        cannot keep; `everywhere`: also the changed ones that are not in this folder, but in its repository."""
        keeper = self.w.core.local_history
        self._submit(functools.partial(_hold, keeper, self.git if everywhere else None, paths), then=lambda done: then(done.result()))

    def _ask_discard(self, path: str) -> None:
        self.hold([path], functools.partial(self._ask_discard_held, path))

    def _ask_discard_held(self, path: str, lost: list[str]) -> None:
        self.ask(f"Discard the changes to {path}? {after_discarding(lost)}", "Discard", lambda: self._act_named("discard", path))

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
        if self._pr_written() == self._pr_filled:  # by the form, maybe for another branch
            self._fill_pr("", "")
        if title is not None:
            self.w.pr_title.value = title
        if body is not None:
            self.w.pr_body.value = body
        self._target = None
        self.w.pr_target.value = "Finding where it opens…"
        self.w.pr_popup.open = True
        self._submit(self._find_target, then=self._found_target)

    def _pr_written(self) -> tuple[str, str]:
        return self.w.pr_title.value, self.w.pr_body.value

    def _fill_pr(self, title: str, body: str) -> None:
        self._pr_filled = title, body
        self.w.pr_title.value, self.w.pr_body.value = title, body

    def _find_target(self) -> tuple[PrTarget, tuple[str, str]] | str:
        try:
            target = self._pr_github.target(self._base())
            return target, self._pr_github.proposed(target)
        except (RuntimeError, OSError) as error:
            return str(error)

    def _found_target(self, future) -> None:
        found = future.result()
        if isinstance(found, str):
            self.w.pr_target.value = found
            return
        self._target, proposal = found
        if self._pr_written() == ("", ""):
            self._fill_pr(*proposal)
        if not self._base():
            self.w.pr_base.value = self._target.base
        self._show_target_text()

    def _base(self) -> str:
        return self.w.pr_base.value.strip()

    def _show_target_text(self) -> None:
        if self._target is not None:
            base = self._base() or self._target.base
            self.w.pr_target.value = f"{base} is the branch checked out: make a new branch first" if goes_nowhere(self._target, base) else target_text(self._target, base)

    def _create_pull_request(self) -> None:
        w = self.w
        title = w.pr_title.value.strip()
        if self._target is None:
            w.status.value = "Not known yet where the pull request opens"
        elif not title:
            w.status.value = "Write a title first"
            w.pr_title.focus()
        elif goes_nowhere(self._target, self._base() or self._target.base):
            w.status.value = w.pr_target.value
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
                then=self._pull_created,
            )

    def _pull_created(self) -> None:
        self._fill_pr("", "")
        self._reread_pulls()

    def _open_row(self, target: tuple) -> None:
        if target[0] == "conflict":
            self.conflicts.open(target[1])
        elif target[0] == "aside":
            self.asides.look(target[1])
        else:
            self._open_diff(target)

    def _open_diff(self, target: tuple) -> None:
        if target[0] == "file":
            _kind, path, staged = target
            key = f"{DIFF}staged:{path}" if staged else f"{DIFF}{path}"
            self.parts.open(key, path, staged)
        else:
            self.show_diff(target[1], functools.partial(self.git.show, target[1]))

    def renamed(self, old: str, new: str) -> dict[str, str]:
        """The open diffs of what was `old` go by their new name: each tab's name before, and now. A staged
        diff stays: git's index has the old name."""
        tabs = {f"{DIFF}{path}": path for path in (key.removeprefix(DIFF) for key in self.diffs) if moved(path, old, new)}
        return {key: self._rename_diff(key, path, moved(path, old, new)) for key, path in tabs.items()}

    def _rename_diff(self, key: str, path: str, now: str) -> str:
        w, new_key = self.w, DIFF + now
        self.diffs[new_key] = self.diffs.pop(key)
        self.parts.forget(key)
        w.open_files.push(new_key)
        w.open_files.erase(w.open_files.to_list().index(key))
        self._submit(functools.partial(self.git.diff_renamed, path, now), then=functools.partial(self._diff_read_again, new_key))
        return new_key

    def _diff_read_again(self, key: str, future) -> None:
        if key in self.diffs and future.exception() is None:
            self.diffs[key].set_text(future.result())

    def show_diff(self, name: str, read: Callable[[], str]) -> None:
        """A diff tab named `name` with what `read` gives, on the worker."""
        self._submit(read, then=functools.partial(self._show_diff, DIFF + name))

    def show_text_diff(self, name: str, text: str) -> str:
        """A diff tab named `name` with `text`, made without git. The tab's key."""
        self._show_diff_text(DIFF + name, text)
        return DIFF + name

    def _show_diff(self, key: str, future) -> None:
        try:
            text = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"git: {error}"
            return
        self._show_diff_text(key, text)

    def _show_diff_text(self, key: str, text: str) -> None:
        w = self.w
        document = self.diffs.get(key)
        if document is None:
            document = self.diffs[key] = w.new_document(text)
            document.set_language(DIFF_LANGUAGE)
        else:
            document.set_text(text)
        if key in w.open_files.to_list():
            w.current_file.value = key
        else:
            w.open_files.push(key)

    def build_diff(self, vb, key: str) -> None:
        if self.is_file_diff(key):
            self.parts.build(vb, key)
        else:
            vb.code_editor(self.diffs[key], read_only=True, minimap=False)

    def has_steps(self, key: str) -> bool:
        """Whether there are changes to go through in the tab `key`."""
        return self.repository and (self.parts.has(key) or self.conflicts.has(key))

    def is_file_diff(self, key: str) -> bool:
        return self.repository and self.parts.has(key)

    def beside(self, path: str) -> tuple[Kept, ...]:
        """What a merge left to look at in a notebook beside its cells' text."""
        return self.conflicts.beside(path) if self.repository else ()

    def said_beside(self, path: str, book: Notebook) -> dict[str, str]:
        """The same in words, by the cell's name, "" for the notebook."""
        return self.conflicts.said_beside(path, book) if self.repository else {}

    def has_conflict(self, path: str) -> bool:
        return self.repository and self.conflicts.has(path)

    def may_ask_agent(self, path: str) -> bool:
        """About a conflict in this file."""
        return self.repository and self.conflicts.may_ask(path)

    def step(self, forward: bool) -> None:
        (self.parts if self.parts.has(self.w.current_file.value) else self.conflicts).step(forward)

    def part_of_diff(self, *words: str) -> None:
        if self.repository:
            self.parts.act_here(*words)

    def _show_bars(self, path: str) -> None:
        document = self.w._documents.get(path)
        if document is not None and path in self._heads:
            document.set_line_changes(
                bars(self._heads[path], document.text, self._letters.get(path))
            )
