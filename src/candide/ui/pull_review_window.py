"""Reviewing a pull request: its files listed in the GitHub panel, a read-only tab per file with the
changes and the comments, and the review sent in one go. The window's pv_* fields; the drafts
are kept in the user's settings until they are sent, never in the project, which could ship its own."""

from __future__ import annotations

import dataclasses
import functools
import json
import pathlib
from collections.abc import Callable

import prism

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_settings
from candide.plugins.github import GitHub
from candide.plugins.github_model import Draft, LineComment
from candide.plugins.pull_review import Pull, PullFile, commentable, read_pull
from candide.ui.new_project import _field
from candide.ui.review_view import change_block
from candide.ui.pull_review_view import Rows, bars, draft_on_hunk, file_label, place_text, rows_of

_PREFIX = "pull:"
_DRAFTS = "review_drafts.json"
_MAX_DRAFTS_BYTES = 4 * 1024 * 1024


def is_pull_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def pull_title(key: str) -> str:
    return "± " + pathlib.PurePosixPath(_path_of(key)).name


def _path_of(key: str) -> str:
    return key.split(":", 2)[2]


class PullReviewSide:
    def __init__(self, window, github: GitHub, submit: Callable, highlight: Callable[[str], str]):
        """`submit(call, *args, then=)` runs gh and git work, then `then(future)` here."""
        self.w = window
        self._github, self._submit, self._highlight = github, submit, highlight
        self._pull: Pull | None = None
        self._comments: list[LineComment] = []
        self._drafts: list[Draft] = []
        self._tabs: dict[str, object] = {}  # tab key -> its document
        self._rows: dict[str, Rows] = {}
        self._buttons: dict[str, object] = {}  # kept when a tab closes, for when it comes back
        self._asked = 0  # the last reading asked for; ending the review drops the answer
        self._sending = False
        # What the popups are open for: the review shown can change under them.
        self._editing: tuple[Pull, Draft, Draft | None] | None = None  # (.., place, the draft it changes)
        self._submitting: tuple[Pull, list[Draft]] | None = None
        window.pv_rows.observe_activate(window.pv_rows_source.activate)
        for button, act in (
            (window.pv_send, self._open_send),
            (window.pv_end, self.end),
            (window.pv_save, self._save_draft),
            (window.pv_delete, self._delete_draft),
            (window.pv_cancel, lambda: setattr(window.pv_popup, "open", False)),
            (window.pv_send_now, self._send),
            (window.pv_send_cancel, lambda: setattr(window.pv_send_popup, "open", False)),
        ):
            button.observe(lambda _clicks, act=act: act())

    def build_section(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.pv_title), vb.spacer(), vb.widget(w.pv_end), vb.widget(w.pv_send),
                    )
                ),
                vb.visible_if(w.pv_note_show, lambda: vb.widget(w.pv_note)),
                vb.tree(w.pv_rows, detail=False),
            )
        )

    def build_comment(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.pv_place),
                vb.widget(w.pv_text),
                vb.hstack(
                    lambda: (
                        vb.visible_if(w.pv_may_delete, lambda: vb.widget(w.pv_delete)),
                        vb.spacer(),
                        vb.widget(w.pv_cancel),
                        vb.widget(w.pv_save),
                    )
                ),
            )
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

    def build_tab(self, vb, key: str) -> None:
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(self._buttons[key]), vb.spacer())),
                vb.code_editor(self._tabs[key], read_only=True),
            )
        )

    def start(self, number: int) -> None:
        """Reviews the pull request as it is now; with drafts left, as it was when they were written,
        since that is what their lines are about."""
        self.w.status.value = f"Reading #{number}…"
        self._asked += 1
        self._submit(self._read, number, then=functools.partial(self._started, self._asked))

    def end(self) -> None:
        """The drafts stay for the next time."""
        self._asked += 1
        self._pull = None
        self._close_popups()
        self.w.pv_active.value = False
        names = self.w.open_files.to_list()
        for key in [key for key in reversed(names) if is_pull_key(key)]:
            self.w.open_files.erase(names.index(key))
        self._tabs.clear()

    def tabs_closed(self, names: set[str]) -> set[str]:
        for key in [key for key in self._tabs if key not in names]:
            del self._tabs[key]
        return {name for name in names if not is_pull_key(name)}

    def step(self, key: str, forward: bool) -> None:
        """Moves the caret of a tab to the next change, or the previous one."""
        document, file = self._tabs[key], self._file(_path_of(key))
        block = change_block(file, document.caret[0], file.text.count("\n") + 1, forward)
        if block is None:
            self.w.status.value = f"no change {'below' if forward else 'above'} the caret"
        else:
            document.set_caret(block, 0)

    def comment_here(self, key: str) -> None:
        """A comment on the caret's line, or on the selected lines, of a tab."""
        file, document = self._file(_path_of(key)), self._tabs[key]
        (first, _), (last, end) = document.selection
        if last > first and end == 0:  # a selection of whole lines ends at the start of the next one
            last -= 1
        if not commentable(file, first + 1, last + 1):
            self.w.status.value = "GitHub takes comments on one change and the three lines around it"
            return
        self._edit(Draft(file.path, "RIGHT", last + 1, "", first + 1 if first != last else None))

    def _read(self, number: int) -> tuple[Pull, list[Draft], list[LineComment], str]:
        """And a word on what is not shown."""
        now = self._github.pull_commits(number)
        head, drafts = _kept(now.repository, number)
        pull = read_pull(self._github, number, now, head or now.head)
        if pull.head != now.head:  # GitHub's line numbers are the newest version's
            return pull, drafts, [], "It changed since your comments: this is the version they are about"
        comments = self._github.line_comments(now.repository, number)
        placed = [comment for comment in comments if comment.line is not None]
        left = len(comments) - len(placed)
        return pull, drafts, placed, f"{left} more on GitHub, not on a line shown here" if left else ""

    def _started(self, asked: int, future) -> None:
        if asked != self._asked:
            return
        try:
            pull, drafts, comments, note = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"review: {error}"
            return
        again = self._pull is not None and _place(self._pull) == _place(pull) and self._pull.head == pull.head
        if self._pull is not None and not again:
            self.end()
        self._close_popups()
        self._pull, self._drafts, self._comments = pull, drafts, comments
        self.w.pv_title.value = f"Review of #{pull.number}"
        self.w.pv_active.value = True
        self.w._reveal_panel("github")
        self.w.status.value = ""
        self.w.pv_note.value, self.w.pv_note_show.value = note, bool(note)
        self._show()
        if not again and (first := next((file for file in pull.files if file.text is not None), None)) is not None:
            self._open(first.path)

    def _close_popups(self) -> None:
        self._editing = self._submitting = None
        self.w.pv_popup.open = self.w.pv_send_popup.open = False

    def _show(self) -> None:
        files = self._pull.files
        talk = [*self._comments, *self._drafts]
        self.w.pv_rows_source.show(
            [file_label(file, sum(c.path == file.path for c in talk)) for file in files],
            [functools.partial(self._open, file.path) for file in files],
        )
        self.w.pv_rows.refresh()
        self.w.pv_send.text = f"Submit ({len(self._drafts)})…" if self._drafts else "Submit…"
        for key in self._tabs:
            self._fill(key)

    def _file(self, path: str) -> PullFile:
        return next(file for file in self._pull.files if file.path == path)

    def _open(self, path: str) -> None:
        file = self._file(path)
        if file.text is None:
            self.w.status.value = f"{path} is not text"
            return
        key = f"{_PREFIX}{self._pull.number}:{path}"
        if key not in self._tabs:
            document = self._tabs[key] = self.w.new_document(file.text)
            document.set_language(self._highlight(path))
            document.set_phantom_click(lambda tag, _word: self._clicked(key, tag))
            if key not in self._buttons:
                button = _field(
                    self.w, prism.button("Comment on this line…", primary=False), f"pv_here_{len(self._buttons)}"
                )
                button.observe(lambda _clicks: self.comment_here(key))
                self._buttons[key] = button
            self._fill(key)
            if (first := change_block(file, -1, file.text.count("\n") + 1, True)) is not None:
                document.set_caret(first, 0)
        self.w._open_tool_tab(key)

    def _fill(self, key: str) -> None:
        file = self._file(_path_of(key))
        on_it = lambda entries: [entry for entry in entries if entry.path == file.path]
        self._rows[key] = rows_of(file, on_it(self._comments), on_it(self._drafts))
        self._tabs[key].set_phantom_lines(self._rows[key].phantoms)
        self._tabs[key].set_line_changes(bars(file), tint=True)

    def _clicked(self, key: str, tag: int) -> None:
        target = self._rows[key].targets[tag]
        if isinstance(target, Draft):
            self._edit(target, target)
        elif isinstance(target, LineComment):  # GitHub shows a comment on the same line as an answer
            self._edit(Draft(target.path, target.side, target.line, ""))
        else:
            self._edit(draft_on_hunk(_path_of(key), target))

    def _edit(self, place: Draft, changed: Draft | None = None) -> None:
        self._editing = self._pull, place, changed
        self.w.pv_place.value = place_text(place)
        self.w.pv_text.value = place.body
        self.w.pv_may_delete.value = changed is not None
        self.w.pv_popup.open = True

    def _save_draft(self) -> None:
        body = self.w.pv_text.value.strip()
        if not body:
            self.w.status.value = "Write a comment first"
            return
        if self._editing is not None:
            _pull, place, changed = self._editing
            self._change_drafts(changed, dataclasses.replace(place, body=body))

    def _delete_draft(self) -> None:
        if self._editing is not None:
            self._change_drafts(self._editing[2], None)

    def _change_drafts(self, old: Draft | None, new: Draft | None) -> None:
        same = self._editing is not None and self._editing[0] is self._pull
        self._editing = None
        self.w.pv_popup.open = False
        if not same:
            return
        self._drafts = [draft for draft in self._drafts if draft is not old] + ([new] if new else [])
        _keep(self._pull, self._drafts)
        self._show()

    def _open_send(self) -> None:
        if self._sending:
            self.w.status.value = "The review is being sent"
            return
        self._submitting = self._pull, list(self._drafts)
        count = len(self._drafts)
        self.w.pv_summary.value = f"Review of #{self._pull.number}, {count} comment{'s' if count != 1 else ''}"
        self.w.pv_send_popup.open = True

    def _send(self) -> None:
        w = self.w
        if self._submitting is None or self._submitting[0] is not self._pull:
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
        _head, drafts = _kept(*_place(pull))
        left = [draft for draft in drafts if draft not in sent]  # one written while it was sent
        _keep(pull, left)
        if self._pull is not None and _place(self._pull) == _place(pull):
            self._drafts = left
            self._show()
            if not left:
                self.start(pull.number)  # with the comments as GitHub shows them


def _place(pull: Pull) -> tuple[str, int]:
    return pull.repository, pull.number


# The drafts on disk: {"SciQLop/speasy#12": {"head": commit, "drafts": [...]}}


def _stored() -> dict:
    stored = read_json(user_settings() / _DRAFTS, _MAX_DRAFTS_BYTES)
    return stored if isinstance(stored, dict) else {}


def _kept(repository: str, number: int) -> tuple[str, list[Draft]]:
    """The version the drafts left are about, and them."""
    entry = _stored().get(f"{repository}#{number}")
    try:
        return entry["head"], [Draft(**draft) for draft in entry["drafts"]]
    except (KeyError, TypeError):  # none, or not ours
        return "", []


def _keep(pull: Pull, drafts: list[Draft]) -> None:
    # simplify: no lock, so two windows writing in the same instant can lose one's drafts; a file
    # per pull request if that shows.
    name = "{}#{}".format(*_place(pull))
    entries = {key: entry for key, entry in _stored().items() if key != name}
    if drafts:
        entries[name] = {"head": pull.head, "drafts": [dataclasses.asdict(draft) for draft in drafts]}
    user_settings().mkdir(parents=True, exist_ok=True)
    write_atomic(user_settings() / _DRAFTS, json.dumps(entries, indent=1))
