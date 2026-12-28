"""Reviewing a pull request, or the user's own changes, in one tab: its files on the left, the changes of the one shown in the
middle, what was said on the caret's line on the right, and the review sent in one go. The window's
pv_* fields; the drafts are kept in the user's settings until they are sent, never in the project,
which could ship its own."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import functools
from collections.abc import Callable
from dataclasses import dataclass

import prism

from candide.core.settings import SettingsError
from candide.core.trust import user_settings
from candide.plugins.change_review import USER, ChangeReview, Talk
from candide.plugins.changed_files import text_of, versions_of, whole, why_no_text
from candide.plugins.git import Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import Draft, LineComment
from candide.plugins.local_review import CHANGES, NoOtherBranch, branch_is_gone, read_local
from candide.plugins.pull_review import Pull, PullFile, commentable, read_pull
from candide.plugins.review_kept import Kept, KeptReviews
from candide.ui.cell_colours import colour
from candide.ui.pull_review_view import (
    Diff,
    PICTURE,
    SAID_LINK,
    Side,
    TALK_LINK,
    Said,
    block_of,
    diff_of,
    digest_of,
    draft_on_hunk,
    folds_of,
    is_open,
    moved_line,
    notes_of,
    overview_text,
    place_text,
    sides_of,
    span_of,
    talk_text,
)
from candide.ui.review_agent import ReviewAgent
from candide.ui.review_view import change_block

_PREFIX = "pull:"
_FAR = "GitHub takes comments on one change and the three lines around it."
_NARROW = 900  # points: the files, the changes and the conversation side by side need more


def is_pull_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def pull_title(key: str) -> str:
    what = key.removeprefix(_PREFIX)
    return f"± #{what}" if what.isdecimal() else f"± {what.capitalize()}"


@dataclass
class _Read:
    """What a pull request's reading gives."""

    pull: Pull
    title: str
    diffs: dict[str, Diff]
    comments: list[LineComment]
    kept: Kept
    note: str  # on what is not shown


class PullReviewSide:
    def __init__(self, window, github: GitHub, highlight: Callable[[str], str], open_web: Callable[[str], None]):
        self.w = window
        self._github, self._highlight, self._open_web = github, highlight, open_web
        # two: files on disk do not wait for GitHub
        self._worker = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="candide-review")
        self._stopped = False
        self._store_of = KeptReviews(user_settings())
        self._review: ChangeReview = window.core.change_review
        self._review.on_change = lambda: window._post(self._talks_changed)
        self._people = window.new_document("")  # shown nowhere
        self._aside = window.new_document("")  # nor is it: a notebook's colours are read in it
        self._agent = ReviewAgent(window, self._review, self._show_agent)
        self._read_one: _Read | None = None
        self._path = ""  # the file shown
        self._carets: dict[str, tuple[int, int]] = {}  # of the files shown before
        self._place: Draft | None = None  # where the prompt's text goes; None: nowhere
        self._unsaved: dict[tuple[str, str, int], str] = {}  # typed at a place, then left
        self._at: tuple[str, int, int] | None = None  # the file and lines the conversation shown is on
        self._target: int | None = None  # the conversation the prompt would answer
        self._revealed: list[int] = []  # rows selected from here, not told back yet
        self._asked = 0  # the last reading asked for; ending the review drops the answer
        self._following = False  # the user's files are being read again
        self._stale = False  # and they changed meanwhile
        self._sending = False
        self._submitting: tuple[Pull, list[Draft]] | None = None  # what the form is open for
        self._sizes, self._heights = [20.0, 56.0, 24.0], [65.0, 35.0]
        self._forgot = False  # the reviews of branches that are gone
        self._is_narrow = False
        self._unobserve = window.core.settings.observe(lambda _now: window._post(self._place_talk))
        self._wire()

    def _wire(self) -> None:
        window = self.w
        self._place_talk()
        files = window.pv_files_source
        files.open, files.see = self._show_file, self._see
        window.pv_files.observe_activate(files.activate)
        window.pv_files.observe_selection(self._selected)
        window.pv_talk.set_link_click(self._follow)
        window.pv_diff.observe_caret(lambda _at: self._show_place())
        for button, act in (
            (window.pv_send, self._open_send),
            (window.pv_next, self.next_file),
            (window.pv_open, self.open_file),
            (window.pv_above, lambda: self.step(False)),
            (window.pv_below, lambda: self.step(True)),
            (window.pv_save, self._save_draft),
            (window.pv_delete, self._delete_draft),
            (window.pv_agent, self._agent.open),
            (window.pv_ask, self._ask),
            (window.pv_resolve, self._resolve),
            (window.pv_send_now, self._send),
            (window.pv_send_cancel, lambda: setattr(window.pv_send_popup, "open", False)),
        ):
            button.observe(lambda _clicks, act=act: act())

    # What it looks like

    def build_tab(self, vb, _key: str) -> None:
        w = self.w
        vb.measured(
            self._measured,
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.pv_title), vb.spacer(), vb.widget(w.pv_seen),
                        vb.visible_if(w.pv_agent_show, lambda: vb.widget(w.pv_agent)),
                        vb.widget(w.pv_next), vb.visible_if(w.pv_send_show, lambda: vb.widget(w.pv_send)),
                    )
                ),
                vb.visible_if(w.pv_note_show, lambda: vb.widget(w.pv_note)),
                vb.split(
                    [
                        lambda: vb.tree(w.pv_files, detail=False, filter=True),
                        lambda: self._build_middle(vb),
                        (w.pv_talk_beside, lambda: self._build_talk(vb)),
                    ],
                    sizes=self._sizes,
                    on_resize=lambda sizes: setattr(self, "_sizes", sizes),
                ),
            )
        )

    def _build_middle(self, vb) -> None:
        vb.split(
            [lambda: self._build_diff(vb), (self.w.pv_talk_below, lambda: self._build_talk(vb))],
            sizes=self._heights,
            on_resize=lambda sizes: setattr(self, "_heights", sizes),
            vertical=True,
        )

    def move_talk(self) -> None:
        """The conversation goes under the changes, for a narrow window, or back beside them."""
        settings = self.w.core.settings
        try:
            settings.set("review_talk_below", not settings.current.review_talk_below)
        except (SettingsError, OSError) as error:
            self.w.status.value = str(error)
        else:
            if self._is_narrow:
                self.w.status.value = "The conversation stays below while the tab is this narrow"

    def _measured(self, width: int) -> None:
        self._is_narrow = width < _NARROW
        self._place_talk()

    def _place_talk(self) -> None:
        below = self._is_narrow or self.w.core.settings.current.review_talk_below
        self.w.pv_talk_below.value, self.w.pv_talk_beside.value = below, not below

    def _build_diff(self, vb) -> None:
        w = self.w
        vb.hstack(
            lambda: (
                vb.widget(w.pv_file), vb.spacer(),
                vb.visible_if(w.pv_open_show, lambda: vb.widget(w.pv_open)),
                vb.widget(w.pv_above), vb.widget(w.pv_below),
            )
        )
        vb.visible_if(w.pv_is_text, lambda: vb.code_editor(w.pv_diff, read_only=True, minimap=False))
        vb.visible_if(w.pv_is_sides, lambda: vb.split([lambda: vb.text_view(w.pv_before), lambda: vb.text_view(w.pv_now)], sizes=[50.0, 50.0]))

    def _build_talk(self, vb) -> None:
        w = self.w
        vb.widget(w.pv_place)
        vb.text_view(w.pv_talk)
        vb.visible_if(
            w.pv_may_type,
            lambda: (
                vb.widget(w.pv_text),
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.pv_may_delete, lambda: vb.widget(w.pv_delete)),
                        vb.visible_if(w.pv_may_resolve, lambda: vb.widget(w.pv_resolve)),
                        vb.spacer(),
                        vb.visible_if(w.pv_may_ask, lambda: vb.widget(w.pv_ask)),
                        vb.visible_if(w.pv_may_write, lambda: vb.widget(w.pv_save)),
                    )
                ),
            ),
        )

    def build_send(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.pv_summary),
                vb.widget(w.pv_verdict),
                vb.widget(w.pv_body),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.pv_send_cancel), vb.widget(w.pv_send_now))),
            )
        )

    # Beginning and ending

    @property
    def active(self) -> bool:
        return self._read_one is not None

    @property
    def pull(self) -> Pull | None:
        return self._read_one.pull if self._read_one else None

    @property
    def drafts(self) -> list[Draft]:
        return self._read_one.kept.drafts if self._read_one else []

    def start(self, what: int | str) -> None:
        """Reviews the pull request of this number as it is now; with drafts left, as it was when they
        were written, since that is what their lines are about. Or the user's own changes (CHANGES, BRANCH)."""
        self.w.status.value = f"Reading #{what}…" if isinstance(what, int) else "Reading the changes…"
        self._start(what, quiet=False)

    def changed(self) -> None:
        """The user's files or commits may be others now: a review of them follows."""
        if not self.active or not self.pull.local:
            return
        if self._following:
            self._stale = True
        else:
            self._following = True
            self._start(self.pull.local, quiet=True)

    def _start(self, what: int | str, quiet: bool) -> None:
        self._asked += 1
        self._submit(self._read, what, then=functools.partial(self._read_done, self._asked, quiet))

    def _submit(self, call, *args, then) -> None:
        if self._stopped:
            return
        future = self._worker.submit(call, *args)
        future.add_done_callback(lambda done: None if done.cancelled() else self.w._post(lambda: then(done)))

    def _read_done(self, asked: int, quiet: bool, future) -> None:
        stale = quiet and self._stale
        if quiet:
            self._following = self._stale = False
        self._started(asked, quiet, future)
        if stale:
            self.changed()

    def stop(self) -> None:
        self._stopped = True
        self._worker.shutdown(wait=False, cancel_futures=True)
        if self.active:
            self._keep_typed()
            self._store()
        self._agent.stop()
        self._unobserve()
        self._review.on_change = lambda: None

    def end(self) -> None:
        """The drafts stay for the next time."""
        self._forget()
        names = self.w.open_files.to_list()
        for index in reversed([index for index, key in enumerate(names) if is_pull_key(key)]):
            self.w.open_files.erase(index)

    def tabs_closed(self, names: set[str]) -> set[str]:
        if self._read_one is not None and self._key() not in names:
            self._forget()
        return {name for name in names if not is_pull_key(name)}

    def _forget(self) -> None:
        self._asked += 1
        self._following = self._stale = False
        if self._read_one is not None:
            self._keep_typed()
            self._store()
        self._read_one, self._submitting, self._path, self._place = None, None, "", None
        self._carets, self._unsaved, self._at, self._target = {}, {}, None, None
        self._clear_diff()
        self.w.pv_file.value = ""
        self._review.close()
        self._agent.about("", "")
        self.w.pv_text.value = ""
        self.w.pv_send_popup.open = False
        self.w._menu_bar.refresh()

    def _key(self) -> str:
        return f"{_PREFIX}{self.pull.local or self.pull.number}"

    def _read(self, what: int | str) -> _Read:
        if isinstance(what, str):
            pull = read_local(self._github.root, what)
            self._forget_gone_branches(pull.key)
            return _Read(pull, pull.title, {file.path: diff_of(file) for file in pull.files}, [], Kept(), "")
        number = what
        now = self._github.pull_commits(number)
        kept = self._store_of.read(f"{now.repository}#{number}")
        pull = read_pull(self._github, number, now, kept.head if kept.drafts else now.head)
        diffs = {file.path: diff_of(file) for file in pull.files}
        if pull.head != now.head:  # GitHub's line numbers are the newest version's
            note = "It changed since your comments: this is the version they are about"
            return _Read(pull, now.title, diffs, [], kept, note)
        comments = self._github.line_comments(now.repository, number)
        placed = [comment for comment in comments if comment.line is not None]
        left = len(comments) - len(placed)
        note = f"{left} more on GitHub, not on a line shown here" if left else ""
        return _Read(pull, now.title, diffs, placed, kept, note)

    def _forget_gone_branches(self, shown: str) -> None:
        if self._forgot:
            return
        self._forgot = True
        gone = functools.cache(branch_is_gone(self._github.root, shown))
        self._store_of.forget(gone)
        self._review.forget(gone)

    def _started(self, asked: int, quiet: bool, future) -> None:
        if asked != self._asked:
            return
        try:
            read = future.result()
        except (RuntimeError, OSError) as error:
            if quiet and isinstance(error, NoOtherBranch):
                self._left_branch()
            else:
                self.w.status.value = f"review: {error}"
            return
        before, pull = self._read_one, read.pull
        same = before is not None and before.pull.key == pull.key
        if quiet and not same:
            self._left_branch()
            return
        if quiet and before.pull.head == pull.head:
            return
        if pull.local and not pull.files and not same:
            every = "every change is committed" if pull.local == CHANGES else f"no commit in {pull.title}"
            self.w.status.value = f"Nothing to review: {every}"
            return
        read.kept = self._store_of.read(pull.key)  # as it is now: the reading took a while, and the user went on
        if read.kept.drafts and read.kept.head != pull.head:  # begun meanwhile, on the version shown
            self.start(pull.number)
            return
        title = self._adopt(read, before, same)
        self._show_read(read, before, title, same)
        if quiet:
            return
        self._open_read_tab()

    def _adopt(self, read: _Read, before: _Read | None, same: bool) -> str:
        """Takes the reading in: what the review is about, and what the user had there; its title."""
        pull = read.pull
        if same:
            self._keep_typed()
            self._follow_lines(before.pull, pull)
        elif self.active:
            self.end()
        self._submitting = None
        self.w.pv_send_popup.open = False
        self._read_one = read
        title = pull.title or f"#{pull.number} {read.title}".strip()
        self._review.open(pull.key, title, pull.files)
        if same:
            self._store()
        else:
            self._agent.about(pull.key, _name_of(pull), local=bool(pull.local))
            self._unsaved = dict(read.kept.typed)
        return title

    def _show_read(self, read: _Read, before: _Read | None, title: str, same: bool) -> None:
        pull = read.pull
        self.w.pv_title.value = title
        self.w.pv_send_show.value = not pull.local
        self.w.pv_open_show.value = bool(pull.local)
        self.w.pv_note.value, self.w.pv_note_show.value = read.note, bool(read.note)
        folders = set(self.w.pv_files_source.folders()) if same else set()
        self._show_files()
        self.w.pv_files.expand_all([node for node in self.w.pv_files_source.folders() if node not in folders])
        if same:
            self._show_again(before.pull)
        else:
            self._show_first()
        self._show_agent()  # last: it asks for the file shown

    def _open_read_tab(self) -> None:
        self.w.status.value = ""
        if self.w.layout.auto_open in ("github", "git"):
            self.w.layout.auto_open = ""  # the panel the review was asked from would lie over it
        self.w._open_tool_tab(self._key())
        self.w._menu_bar.refresh()

    def _left_branch(self) -> None:
        self.end()
        self.w.status.value = "Another branch is checked out: the review was closed"

    def _show_first(self) -> None:
        self._path = ""
        first = self._first_file()
        if first:
            self._show_file(first)
            return
        self._place, self._talk = None, "Nothing left to review."
        self._clear_diff()
        for label in (self.w.pv_file, self.w.pv_place):
            label.value = ""
        for shown in (self.w.pv_may_type, self.w.pv_may_resolve, self.w.pv_may_delete):
            shown.value = False
        self.w.pv_talk.set_text(self._talk, markdown=True)

    def _show_again(self, before: Pull) -> None:
        """A newer version: the same place of the same file, with what the user had opened there."""
        path = self._path
        old, new = next((file for file in before.files if file.path == path), None), self._files().get(path)
        if new is None or old is None:
            self._show_first()
        elif new == old:
            self._show_said()
        else:
            folded = {fold[:2] for fold in self.w.pv_diff.folds}
            opened = [fold for fold in folds_of(old, self._said()) if fold[:2] not in folded]
            lines = {moved_line(old.text or "", new.text or "", line) for first, count, _ in opened for line in range(first, first + count)}
            self._path, self._place = "", None
            self._show_file(path)
            self.w.pv_diff.set_folds([fold for fold in self.w.pv_diff.folds if lines.isdisjoint(range(fold[0], fold[0] + fold[1]))])

    def _follow_lines(self, before: Pull, now: Pull) -> None:
        """What was typed, and the carets, go with their lines to a newer version."""
        if self._path:
            self._carets[self._path] = self.w.pv_diff.caret
        old, new = ({file.path: file.text or "" for file in pull.files} for pull in (before, now))
        moved = {path for path in old.keys() & new.keys() if old[path] != new[path]}
        line_of = lambda path, line: moved_line(old[path], new[path], line) if path in moved else line
        self._carets = {path: (line_of(path, line), byte) for path, (line, byte) in self._carets.items()}
        self._unsaved = {
            (path, side, line_of(path, line - 1) + 1 if side == "RIGHT" else line): text
            for (path, side, line), text in self._unsaved.items()
        }

    def _first_file(self) -> str:
        order = self.w.pv_files_source.order()
        return next((path for path in order if not self._is_seen(path)), order[0] if order else "")

    # The files

    def _files(self) -> dict[str, PullFile]:
        return {file.path: file for file in self.pull.files}

    def _show_files(self) -> None:
        talks = {file.path: sum(one.path == file.path and is_open(one) for one in self._all_said()) for file in self.pull.files}
        seen = {path for path in self._files() if self._is_seen(path)}
        self._review.set_seen(seen)
        self.w.pv_files_source.show(self.pull.files, talks, seen, self._review.order())
        self.w.pv_files.refresh()
        self.w.pv_seen.value = f"{len(seen)} of {len(self.pull.files)} seen"
        self.w.pv_send.text = f"Submit ({len(self.drafts)})…" if self.drafts else "Submit…"

    def _is_seen(self, path: str) -> bool:
        return self._read_one.kept.seen.get(path) == digest_of(self._files()[path])

    def _see(self, paths: list[str], seen: bool) -> None:
        marks, files = self._read_one.kept.seen, self._files()
        for path in paths:
            if seen:
                marks[path] = digest_of(files[path])
            else:
                marks.pop(path, None)
        self._store()
        self._show_files()

    def next_file(self) -> None:
        """Marks the file shown as seen, and shows the next one that is not."""
        if not self.active or not self._path:
            return
        self._see([self._path], True)
        order = self.w.pv_files_source.order()
        at = order.index(self._path)
        left = [path for path in [*order[at + 1 :], *order[:at]] if not self._is_seen(path)]
        if left:
            self._show_file(left[0])
        else:
            self.w.status.value = "Every file was seen"

    def open_file(self) -> None:
        """The file itself, at the line shown: to change it."""
        file = self._files().get(self._path) if self.active else None
        if file is None or file.kind == "deleted":
            self.w.status.value = "This file is gone" if file else "No file is shown"
        else:
            self.w._go_to_line(file.path, self.w.pv_diff.caret[0])

    def _selected(self, nodes: list[int]) -> None:
        """The arrow keys show the files as they go over them, a click too."""
        if len(nodes) != 1:
            return
        node = nodes[0]
        if node in self._revealed:  # ours, told late: another file may show by now
            del self._revealed[: self._revealed.index(node) + 1]
        elif self.active:
            self.w.pv_files_source.activate(node)

    def _show_file(self, path: str) -> None:
        if not self.active or not path or path == self._path:
            return
        if self._path:
            self._carets[self._path] = self.w.pv_diff.caret
        self._keep_typed()
        self._path, self._place = path, None
        file, diff, document = self._files()[path], self._read_one.diffs[path], self.w.pv_diff
        self.w.pv_file.value = path if file.text is not None else f"{path}: {why_no_text(file)}"
        self._clear_diff()
        self.w.pv_is_text.value, self.w.pv_is_sides.value = file.text is not None, file.text is None
        if file.text is None:
            self._show_versions(file)
        document.set_text(diff.file.text or "")
        colour(document, self._aside, diff.language or self._highlight(path), diff.code)
        document.set_phantom_lines(diff.phantoms, words=diff.removed_words)
        document.set_line_changes(diff.bars, tint=True)
        document.set_changed_words(diff.added_words)
        document.set_folds(folds_of(file, self._said()))
        self._show_said()
        node = self.w.pv_files_source.node_of(path)
        if self._revealed or self.w.pv_files.selected != node:
            self._revealed.append(node)
            self.w.pv_files.reveal(node)
        if path in self._carets:
            document.set_caret(*self._carets[path])
        elif (first := change_block(diff.file, -1, len((file.text or "").split("\n")), True)) is not None:
            document.jump_to(first, 0)
        self._show_place()

    def _show_versions(self, file: PullFile) -> None:
        """What it was beside what it is, once they are read; its text, for one that was only too much to read with the others."""
        self._show_sides(Side(""), Side(""))
        self._submit(_read_versions, Git(self._github.root), file, then=functools.partial(self._versions_read, file))

    def _versions_read(self, file: PullFile, future) -> None:
        if not self.active or self._files().get(self._path) is not file:
            return
        try:
            text, sides = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"review: {error}"
            return
        if text is not None:
            self._now_read(dataclasses.replace(whole(file.path, text), version=file.version))
        else:
            self._show_sides(*sides)

    def _show_sides(self, before: Side, now: Side) -> None:
        for page, side in ((self.w.pv_before, before), (self.w.pv_now, now)):
            page.set_text(side.page, markdown=prism.has_markdown)
            if prism.has_markdown:
                page.set_image(PICTURE, *(side.picture or (None,)))

    def _now_read(self, file: PullFile) -> None:
        read = self._read_one
        read.pull = dataclasses.replace(read.pull, files=tuple(file if each.path == file.path else each for each in read.pull.files))
        read.diffs[file.path] = diff_of(file)
        self._review.open(read.pull.key, self.w.pv_title.value, read.pull.files)
        self._show_files()
        self._path, self._place = "", None
        self._show_file(file.path)

    def _clear_diff(self) -> None:
        document = self.w.pv_diff
        document.set_folds([])
        document.set_phantom_lines([])
        document.set_line_notes([])
        document.set_line_changes([], tint=True)
        document.set_changed_words([])
        document.set_text("")

    def step(self, forward: bool) -> None:
        """Moves the caret to the next change, or the previous one."""
        if not self.active or self._path not in self._files():
            return
        file = self._read_one.diffs[self._path].file
        block = change_block(file, self.w.pv_diff.caret[0], (file.text or "").count("\n") + 1, forward)
        if block is None:
            self.w.status.value = f"no change {'below' if forward else 'above'} the caret"
        else:
            self.w.pv_diff.jump_to(block, 0)

    # What is said on a line

    def _all_said(self) -> list[Said]:
        return [*self._read_one.comments, *self._review.talks(), *self.drafts]

    def _said(self) -> list[Said]:
        return [one for one in self._all_said() if one.path == self._path]

    def _show_said(self) -> None:
        if not self._path:
            return
        self._keep_typed()
        self._place = None
        self._show_notes()
        self._show_place()

    def _show_notes(self) -> None:
        file, said = self._files()[self._path], self._said()
        self.w.pv_diff.set_line_notes(notes_of(file, said))
        blocks = [block for one in said if is_open(one) and (block := block_of(file, one)) is not None]
        folds = self.w.pv_diff.folds
        kept = [fold for fold in folds if not any(fold[0] <= block < fold[0] + fold[1] for block in blocks)]
        if len(kept) != len(folds):
            self.w.pv_diff.set_folds(kept)

    def _show_place(self) -> None:
        """What was said on the caret's line, or on the lines selected, and what the user would add."""
        if not self.active or not self._path:
            return
        file = self._files()[self._path]
        first, last = self._lines()
        spans = [(one, span_of(file, one)) for one in self._said()]
        here = [one for one, span in spans if span is not None and span[0] <= last and first <= span[1]]
        talk = self._chosen(here, (self._path, first, last))
        self._target = talk.id if talk else None
        w = self.w
        if talk is not None and talk not in here:  # on an older version, picked in the overview
            sendable, mine, here = None, None, [talk]
            place = Draft(talk.path, "OLDER", talk.line, "", talk.first)
            w.pv_place.value = f"{place_text(place)}, on an older version"
        else:
            mine = next((one for one in reversed(here) if isinstance(one, Draft)), None)
            sendable = mine or self._place_of(file, first, last)
            lines = Draft(file.path, "RIGHT", last + 1, "", first + 1 if first != last else None)
            place = sendable or (lines if self._agent.available and file.text is not None else None)
            w.pv_place.value = place_text(place or lines)
        self._keep_typed()
        w.pv_may_type.value = place is not None
        w.pv_may_write.value = sendable is not None
        w.pv_may_ask.value = place is not None and self._agent.available
        w.pv_ask.text = "Answer" if talk else "Ask the agent"
        w.pv_may_resolve.value = talk is not None and talk.open
        w.pv_may_delete.value = mine is not None
        w.pv_save.text = "Change" if mine else "Add to my review"
        text = talk_text([one for one in here if one is not mine], self._target)
        text = text or self._overview(sendable is not None)
        if text != self._talk:
            self._talk = text
            w.pv_talk.set_text(text, markdown=True)
            w._page_pictures.show_said("review", w.pv_talk, self._pictures_of([one for one in here if isinstance(one, LineComment)]))
        if place != self._place:
            self._place = place
            w.pv_text.value = self._unsaved.pop(_key_of(place), place.body) if place else ""

    def _pictures_of(self, comments: list[LineComment]) -> list[str]:
        """What a page of these comments alone names: read as Markdown, as the page that shows them is."""
        self._people.set_text(talk_text(comments), markdown=True)
        return self._people.images()

    def _chosen(self, here: list[Said], at: tuple[str, int, int]) -> Talk | None:
        """The conversation an answer goes to: the one it went to, while the user stays or writes;
        else the newest open one here."""
        stayed, self._at = at == self._at, at
        now = next((talk for talk in self._review.talks() if talk.id == self._target), None)
        writing = self._place is not None and self.w.pv_text.value.strip() not in ("", self._place.body)
        if now is not None and (now in here and (now.open or (stayed and writing)) or (stayed and now.older)):
            return now
        if stayed and writing and self._target is None:
            return None  # a new question, whatever begins here meanwhile
        talks = [one for one in here if isinstance(one, Talk)]
        return next((talk for talk in reversed(talks) if talk.open), talks[-1] if talks else None)

    def _overview(self, may_write: bool) -> str:
        """For a line nothing was said on."""
        hint = "Nothing was said here yet." if may_write or self.pull.local else _FAR
        if self._agent.state() == "working":
            hint = "The agent is reading the change: what it points at shows here."
        said = self._all_said()
        return f"{hint}\n\n{overview_text(said)}" if any(map(is_open, said)) else hint

    def _follow(self, target: str) -> None:
        """A link of the conversation: a comment of the overview, or what its author linked to."""
        if not self.active:
            return
        said, at = self._all_said(), target.removeprefix(SAID_LINK)
        if target.startswith(TALK_LINK):
            self._pick(target.removeprefix(TALK_LINK))
        elif at == target:
            self.w.open_drawing(target, f"#{self.pull.number}") or self._open_web(target)
        elif at.isdecimal() and int(at) < len(said):
            self._go_to(said[int(at)])

    def _pick(self, number: str) -> None:
        if number.isdecimal() and any(talk.id == int(number) for talk in self._review.talks()):
            self._keep_typed()
            self._target, self._place = int(number), None
            self._show_place()

    def step_talk(self, forward: bool) -> None:
        """Goes to the next comment or open conversation, in the files' order; after the last, the first."""
        if not self.active or not self._path:
            return
        order = {path: index for index, path in enumerate(self.w.pv_files_source.order())}
        files, places = self._files(), {}
        for one in self._all_said():
            if is_open(one) and one.path in files and (block := block_of(files[one.path], one)) is not None:
                places.setdefault((order[one.path], block), one)
        if not places:
            self.w.status.value = "Nothing was said in this review yet"
            return
        now, ahead = (order[self._path], self.w.pv_diff.caret[0]), sorted(places)
        if forward:
            place = next((each for each in ahead if each > now), ahead[0])
        else:
            place = next((each for each in reversed(ahead) if each < now), ahead[-1])
        self._go_to(places[place])

    def _go_to(self, one: Said) -> None:
        file = self._files().get(one.path)
        block = block_of(file, one) if file is not None else None
        if isinstance(one, Talk):
            self._keep_typed()
            self._target, self._place = one.id, None
        if block is None:
            self._show_place()
        else:
            self._show_file(one.path)
            self.w.pv_diff.jump_to(block, 0)

    _talk = ""  # what pv_talk shows

    # With the agent

    def _show_agent(self) -> None:
        w, state = self.w, self._agent.state()
        w.pv_agent_show.value = self._agent.available
        w.pv_agent.text = {"": "Ask an agent", "working": "Agent working…", "ready": "Agent"}[state]
        self._show_place()

    def _talks_changed(self) -> None:
        if not self.active:
            return
        self._show_files()
        if self._path:
            self._show_notes()
            self._show_place()

    def _ask(self) -> None:
        """The typed text goes to the agent: in the conversation here, or in a new one."""
        text = self.w.pv_text.value.strip()
        if not text:
            self.w.status.value = "Write your question first"
            return
        if self._place is None or not self._agent.available:
            return
        try:
            talk = self._review.say(self._target, USER, text) if self._target else self._begun(text)
        except ValueError as error:
            self.w.status.value = str(error)
            return
        self.w.pv_text.value = self._place.body if self._place else ""
        self._agent.tell(talk)

    def _begun(self, text: str) -> Talk:
        path, first, last = self._at
        count = max(1, (self._files()[path].text or "").removesuffix("\n").count("\n") + 1)
        return self._review.begin(path, min(last + 1, count), min(first + 1, count), text, who=USER, kind="question")

    def _resolve(self) -> None:
        if self._target is not None:
            self._review.resolve(self._target)

    def _store(self) -> bool:
        """Takes in what another window changed. False when it has comments on another version: that one is shown instead."""
        self._read_one.kept.typed = dict(self._unsaved)
        kept = self._read_one.kept = self._store_of.write(self.pull.key, self.pull.head, self._read_one.kept)
        self._unsaved = dict(kept.typed)
        return kept.head == self.pull.head or not kept.drafts

    def _show_other_version(self) -> None:
        self.start(self.pull.number)
        self.w.status.value = "Another window has comments on another version of it: it is shown, and what you wrote is at its line"

    def _keep_typed(self) -> None:
        """What was typed at a place and not added comes back with the caret."""
        if self._place is not None and (typed := self.w.pv_text.value) != self._place.body:
            self._unsaved[_key_of(self._place)] = typed
        elif self._place is not None:
            self._unsaved.pop(_key_of(self._place), None)

    def _lines(self) -> tuple[int, int]:
        (first, _), (last, end) = self.w.pv_diff.selection
        if last > first and end == 0:  # a selection of whole lines ends at the start of the next one
            last -= 1
        return first, last

    def _place_of(self, file: PullFile, first: int, last: int) -> Draft | None:
        """Where a comment for GitHub would go."""
        if self.pull.local:
            return None
        if file.kind == "deleted" and file.hunks:
            return draft_on_hunk(file.path, file.hunks[0])
        if not commentable(file, first + 1, last + 1):
            return None
        return Draft(file.path, "RIGHT", last + 1, "", first + 1 if first != last else None)

    def _save_draft(self) -> None:
        body = self.w.pv_text.value.strip()
        if not body:
            self.w.status.value = "Write a comment first"
        elif self._place is not None and self.w.pv_may_write.value:
            self._change_drafts(self._place, dataclasses.replace(self._place, body=body))

    def _delete_draft(self) -> None:
        if self._place is not None:
            self._change_drafts(self._place, None)

    def _change_drafts(self, old: Draft, new: Draft | None) -> None:
        kept = self._read_one.kept
        kept.drafts = [draft for draft in kept.drafts if draft != old] + ([new] if new else [])
        self._unsaved.pop(_key_of(old), None)
        together = self._store()
        self._place = None  # what was typed is now a draft, or gone
        if not together:
            self._show_other_version()
            return
        self._show_files()
        self._show_said()

    # Sending

    def _open_send(self) -> None:
        if not self.active or self.pull.local:
            return
        if self._sending:
            self.w.status.value = "The review is being sent"
            return
        self._keep_typed()
        if not self._store():  # another window may have sent it already
            self._show_other_version()
            return
        self._show_files()
        self._submitting = self.pull, list(self.drafts)
        count = len(self.drafts)
        self.w.pv_summary.value = f"Review of #{self.pull.number}, {count} comment{'s' if count != 1 else ''}"
        self.w.pv_send_popup.open = True

    def _send(self) -> None:
        w = self.w
        if self._submitting is None or self._submitting[0] is not self.pull:
            return
        pull, sent = self._submitting
        verdict, body = w.pv_verdict.value, w.pv_body.value.strip()
        if verdict != "Approve" and not body and not sent:
            w.status.value = "Write something first"
            return
        self._submitting = None
        w.pv_send_popup.open = False
        w.status.value = "Sending the review…"
        self._sending = True
        self._submit(
            self._github.send_review, pull.repository, pull.number, pull.head, verdict, body, sent,
            then=functools.partial(self._sent, pull, sent),
        )

    def _sent(self, pull: Pull, sent: list[Draft], future) -> None:
        self._sending = False
        try:
            ok, said = future.result()
        except OSError as error:
            ok, said = False, str(error)
        if not ok:
            self.w.status.value = f"Not sent: {' '.join(said.split())}"
            return
        self.w.pv_body.value = ""
        self.w.status.value = "Review sent"
        kept = self._store_of.read(pull.key)
        kept.drafts = [draft for draft in kept.drafts if draft not in sent]  # one written while it was sent
        kept = self._store_of.write(pull.key, pull.head, kept)
        if self.active and self.pull.key == pull.key:
            self._read_one.kept = kept
            self._show_files()
            self._show_said()
            if not kept.drafts:
                self.start(pull.number)  # with the comments as GitHub shows them


def _read_versions(git: Git, file: PullFile) -> tuple[str | None, tuple[Side, Side]]:
    versions = versions_of(git, file)
    return (text_of(versions[1]) if file.unread else None), sides_of(file, versions)


def _key_of(place: Draft) -> tuple[str, str, int]:
    return place.path, place.side, place.line


def _name_of(pull: Pull) -> str:
    """What the agent is told it is; a branch's name is its author's words, and stays out."""
    if not pull.local:
        return f"pull request #{pull.number}"
    return "my uncommitted changes" if pull.local == CHANGES else "the branch checked out here"

