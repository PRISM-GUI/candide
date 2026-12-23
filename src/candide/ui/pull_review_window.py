"""Reviewing a pull request in one tab: its files on the left, the changes of the one shown in the
middle, what was said on the caret's line on the right, and the review sent in one go. The window's
pv_* fields; the drafts are kept in the user's settings until they are sent, never in the project,
which could ship its own."""

from __future__ import annotations

import dataclasses
import functools
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from candide.core.files import read_json, write_atomic
from candide.core.trust import user_settings
from candide.plugins.change_review import USER, ChangeReview, Talk
from candide.plugins.github import GitHub
from candide.plugins.github_model import Draft, LineComment
from candide.plugins.pull_review import Pull, PullFile, commentable, read_pull
from candide.ui.pull_review_view import (
    Diff,
    SAID_LINK,
    Said,
    block_of,
    diff_of,
    digest_of,
    draft_on_hunk,
    folds_of,
    is_open,
    notes_of,
    overview_text,
    place_text,
    talk_text,
)
from candide.ui.review_agent import ReviewAgent
from candide.ui.review_view import change_block

_PREFIX = "pull:"
_DRAFTS = "review_drafts.json"
_MAX_DRAFTS_BYTES = 4 * 1024 * 1024
_FAR = "GitHub takes comments on one change and the three lines around it."


def is_pull_key(key: str) -> bool:
    return key.startswith(_PREFIX)


def pull_title(key: str) -> str:
    return f"± #{key.removeprefix(_PREFIX)}"


@dataclass
class _Read:
    """What a pull request's reading gives."""

    pull: Pull
    title: str
    diffs: dict[str, Diff]
    comments: list[LineComment]
    kept: _Kept
    note: str  # on what is not shown


@dataclass
class _Kept:
    """What the user leaves of a review between two sittings."""

    head: str = ""  # the version the drafts are about
    drafts: list[Draft] = field(default_factory=list)
    seen: dict[str, str] = field(default_factory=dict)  # path -> digest of the changes seen
    talks: tuple[Talk, ...] = ()
    order: tuple[str, ...] = ()  # the agent's, to read the files in


class PullReviewSide:
    def __init__(self, window, github: GitHub, submit: Callable, highlight: Callable[[str], str], open_web: Callable[[str], None]):
        """`submit(call, *args, then=)` runs gh and git work, then `then(future)` here."""
        self.w = window
        self._github, self._submit, self._highlight, self._open_web = github, submit, highlight, open_web
        self._review: ChangeReview = window.core.change_review
        self._review.on_change = lambda: window._post(self._talks_changed)
        self._agent = ReviewAgent(window, self._review, self._show_agent)
        self._read_one: _Read | None = None
        self._path = ""  # the file shown
        self._carets: dict[str, tuple[int, int]] = {}  # of the files shown before
        self._place: Draft | None = None  # where the prompt's text goes; None: nowhere
        self._unsaved: dict[tuple[str, str, int], str] = {}  # typed at a place, then left
        self._revealed: list[int] = []  # rows selected from here, not told back yet
        self._asked = 0  # the last reading asked for; ending the review drops the answer
        self._sending = False
        self._submitting: tuple[Pull, list[Draft]] | None = None  # what the form is open for
        self._sizes = [20.0, 56.0, 24.0]
        files = window.pv_files_source
        files.open, files.see = self._show_file, self._see
        window.pv_files.observe_activate(files.activate)
        window.pv_files.observe_selection(self._selected)
        window.pv_talk.set_link_click(self._follow)
        window.pv_diff.observe_caret(lambda _at: self._show_place())
        for button, act in (
            (window.pv_send, self._open_send),
            (window.pv_next, self.next_file),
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
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.pv_title), vb.spacer(), vb.widget(w.pv_seen),
                        vb.visible_if(w.pv_agent_show, lambda: vb.widget(w.pv_agent)),
                        vb.widget(w.pv_next), vb.widget(w.pv_send),
                    )
                ),
                vb.visible_if(w.pv_note_show, lambda: vb.widget(w.pv_note)),
                vb.split(
                    [lambda: vb.tree(w.pv_files, detail=False, filter=True), lambda: self._build_diff(vb), lambda: self._build_talk(vb)],
                    sizes=self._sizes,
                    on_resize=lambda sizes: setattr(self, "_sizes", sizes),
                ),
            )
        )

    def _build_diff(self, vb) -> None:
        w = self.w
        vb.hstack(lambda: (vb.widget(w.pv_file), vb.spacer(), vb.widget(w.pv_above), vb.widget(w.pv_below)))
        vb.code_editor(w.pv_diff, read_only=True, minimap=False)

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

    def start(self, number: int) -> None:
        """Reviews the pull request as it is now; with drafts left, as it was when they were written,
        since that is what their lines are about."""
        self.w.status.value = f"Reading #{number}…"
        self._asked += 1
        self._submit(self._read, number, then=functools.partial(self._started, self._asked))

    def stop(self) -> None:
        self._agent.stop()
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
        self._read_one, self._submitting, self._path, self._place = None, None, "", None
        self._carets, self._unsaved = {}, {}
        self._review.close()
        self._agent.about("", "")
        self.w.pv_text.value = ""
        self.w.pv_send_popup.open = False
        self.w._menu_bar.refresh()

    def _key(self) -> str:
        return f"{_PREFIX}{self.pull.number}"

    def _read(self, number: int) -> _Read:
        now = self._github.pull_commits(number)
        kept = _kept(now.repository, number)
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

    def _started(self, asked: int, future) -> None:
        if asked != self._asked:
            return
        try:
            read = future.result()
        except (RuntimeError, OSError) as error:
            self.w.status.value = f"review: {error}"
            return
        pull = read.pull
        again = self.pull is not None and _place(self.pull) == _place(pull) and self.pull.head == pull.head
        if self.active and not again:
            self.end()
        self._submitting = None
        self.w.pv_send_popup.open = False
        if again:
            read.kept.talks, read.kept.order = self._review.talks(), self._review.order()
        self._read_one = read
        self._review.open(f"#{pull.number} {read.title}".strip(), pull.files, read.kept.talks, read.kept.order)
        if not again:
            self._agent.about("{}#{}".format(*_place(pull)), f"pull request #{pull.number}")
        self._show_agent()
        self.w.pv_title.value = f"#{pull.number} {read.title}".strip()
        self.w.status.value = ""
        self.w.pv_note.value, self.w.pv_note_show.value = read.note, bool(read.note)
        self._show_files()
        self.w.pv_files.expand_all(self.w.pv_files_source.folders())
        if again:
            self._show_said()
        else:
            self._show_file(self._first_file())
        if self.w.layout.auto_open == "github":
            self.w.layout.auto_open = ""  # the panel the review was asked from would lie over it
        self.w._open_tool_tab(self._key())
        self.w._menu_bar.refresh()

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

    def _see(self, path: str, seen: bool) -> None:
        marks = self._read_one.kept.seen
        if seen:
            marks[path] = digest_of(self._files()[path])
        else:
            marks.pop(path, None)
        _keep(self.pull, self._read_one.kept)
        self._show_files()

    def next_file(self) -> None:
        """Marks the file shown as seen, and shows the next one that is not."""
        if not self.active or not self._path:
            return
        self._see(self._path, True)
        order = self.w.pv_files_source.order()
        at = order.index(self._path)
        left = [path for path in [*order[at + 1 :], *order[:at]] if not self._is_seen(path)]
        if left:
            self._show_file(left[0])
        else:
            self.w.status.value = "Every file was seen"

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
        self.w.pv_file.value = path if file.text is not None else f"{path} is not text, or is too big to show"
        document.set_folds([])
        document.set_phantom_lines([])
        document.set_text(file.text or "")
        document.set_language(self._highlight(path))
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
        elif (first := change_block(file, -1, len((file.text or "").split("\n")), True)) is not None:
            document.jump_to(first, 0)
        self._show_place()

    def step(self, forward: bool) -> None:
        """Moves the caret to the next change, or the previous one."""
        file = self._files().get(self._path) if self.active else None
        if file is None:
            return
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
        self.w.pv_diff.set_line_notes(notes_of(self._files()[self._path], self._said()))
        self._place = None
        self._show_place()

    def _show_place(self) -> None:
        """What was said on the caret's line, or on the lines selected, and what the user would add."""
        if not self.active or not self._path:
            return
        file = self._files()[self._path]
        first, last = self._lines()
        here = [one for one in self._said() if (block := block_of(file, one)) is not None and first <= block <= last]
        mine = next((one for one in reversed(here) if isinstance(one, Draft)), None)
        self._talk_here = next((one for one in reversed(here) if isinstance(one, Talk)), None)
        sendable = mine or self._place_of(file, first, last)
        lines = Draft(file.path, "RIGHT", last + 1, "", first + 1 if first != last else None)
        may_ask = self._agent.available and file.text is not None
        place = sendable or (lines if may_ask else None)
        self._keep_typed()
        w = self.w
        w.pv_place.value = place_text(place or lines)
        w.pv_may_type.value = place is not None
        w.pv_may_write.value = sendable is not None
        w.pv_may_ask.value = may_ask
        w.pv_ask.text = "Answer" if self._talk_here else "Ask the agent"
        w.pv_may_resolve.value = self._talk_here is not None and self._talk_here.open
        w.pv_may_delete.value = mine is not None
        w.pv_save.text = "Change" if mine else "Add to my review"
        text = talk_text([one for one in here if one is not mine])
        text = text or self._overview(sendable is not None)
        if text != self._talk:
            self._talk = text
            w.pv_talk.set_text(text, markdown=True)
        if place != self._place:
            self._place = place
            w.pv_text.value = self._unsaved.pop(_key_of(place), place.body) if place else ""

    def _overview(self, may_write: bool) -> str:
        """For a line nothing was said on."""
        hint = "Nothing was said here yet." if may_write else _FAR
        if self._agent.state() == "working":
            hint = "The agent is reading the change: what it points at shows here."
        said = self._all_said()
        return f"{hint}\n\n{overview_text(said)}" if any(map(is_open, said)) else hint

    def _follow(self, target: str) -> None:
        """A link of the conversation: a comment of the overview, or what its author linked to."""
        said = self._all_said() if self.active else []
        at = target.removeprefix(SAID_LINK)
        if at == target:
            self._open_web(target)
        elif at.isdecimal() and int(at) < len(said):
            self._go_to(said[int(at)])

    def _go_to(self, one: Said) -> None:
        self._show_file(one.path)
        if (block := block_of(self._files()[one.path], one)) is not None:
            self.w.pv_diff.jump_to(block, 0)

    _talk = ""  # what pv_talk shows
    _talk_here: Talk | None = None  # the conversation at the caret

    # With the agent

    def _show_agent(self) -> None:
        w, state = self.w, self._agent.state()
        w.pv_agent_show.value = self._agent.available
        w.pv_agent.text = {"": "Ask an agent", "working": "Agent working…", "ready": "Agent"}[state]
        self._show_place()

    def _talks_changed(self) -> None:
        if not self.active:
            return
        kept = self._read_one.kept
        kept.talks, kept.order = self._review.talks(), self._review.order()
        if not _keep(self.pull, kept):
            self.w.status.value = "The conversations are too long to be kept for the next time"
        self._show_files()
        if self._path:
            self.w.pv_diff.set_line_notes(notes_of(self._files()[self._path], self._said()))
            self._show_place()

    def _ask(self) -> None:
        """The typed text goes to the agent: in the conversation here, or in a new one."""
        text = self.w.pv_text.value.strip()
        if not text:
            self.w.status.value = "Write your question first"
            return
        if self._place is None or not self._agent.available:
            return
        first, last = self._lines()
        talk = self._talk_here
        if talk is None:
            talk = self._review.begin(self._path, last + 1, first + 1, text, who=USER, kind="question")
        else:
            self._review.say(talk.id, USER, text)
            talk = next(each for each in self._review.talks() if each.id == talk.id)
        self.w.pv_text.value = self._place.body
        self._agent.tell(talk)

    def _resolve(self) -> None:
        if self._talk_here is not None:
            self._review.resolve(self._talk_here.id)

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
        kept.head = self.pull.head
        _keep(self.pull, kept)
        self._place = None  # what was typed is now a draft, or gone
        self._show_files()
        self._show_said()

    # Sending

    def _open_send(self) -> None:
        if not self.active:
            return
        if self._sending:
            self.w.status.value = "The review is being sent"
            return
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
        kept = _kept(*_place(pull))
        kept.drafts = [draft for draft in kept.drafts if draft not in sent]  # one written while it was sent
        _keep(pull, kept)
        if self.active and _place(self.pull) == _place(pull):
            self._read_one.kept = kept
            self._show_files()
            self._show_said()
            if not kept.drafts:
                self.start(pull.number)  # with the comments as GitHub shows them


def _key_of(place: Draft) -> tuple[str, str, int]:
    return place.path, place.side, place.line


def _place(pull: Pull) -> tuple[str, int]:
    return pull.repository, pull.number


# On disk: {"SciQLop/speasy#12": {"head": commit, "drafts": [...], "seen": {path: digest}, "talks": [...], "order": [...]}}


def _stored() -> dict:
    stored = read_json(user_settings() / _DRAFTS, _MAX_DRAFTS_BYTES)
    return stored if isinstance(stored, dict) else {}


def _kept(repository: str, number: int) -> _Kept:
    entry = _stored().get(f"{repository}#{number}")
    try:
        seen = {str(path): str(digest) for path, digest in entry.get("seen", {}).items()}
        talks = tuple(_talk(talk) for talk in entry.get("talks", ()))
        order = tuple(map(str, entry.get("order", ())))
        return _Kept(str(entry["head"]), [Draft(**draft) for draft in entry["drafts"]], seen, talks, order)
    except (AttributeError, KeyError, TypeError, ValueError):  # none, or not ours
        return _Kept()


def _talk(entry: dict) -> Talk:
    return Talk(**{**entry, "said": tuple((str(who), str(text)) for who, text in entry["said"])})


def _keep(pull: Pull, kept: _Kept) -> bool:
    """False when the conversations are too long to be kept; the rest is."""
    # simplify: no lock, so two windows writing in the same instant can lose one's drafts; a file
    # per pull request if that shows.
    name = "{}#{}".format(*_place(pull))
    entries = {key: entry for key, entry in _stored().items() if key != name}
    if kept.drafts or kept.seen or kept.talks:
        entries[name] = {
            "head": pull.head, "drafts": [dataclasses.asdict(draft) for draft in kept.drafts], "seen": kept.seen,
            "talks": [dataclasses.asdict(talk) for talk in kept.talks], "order": kept.order,
        }
    data = json.dumps(entries, indent=1)
    if too_long := bool(kept.talks) and len(data) > _MAX_DRAFTS_BYTES:
        entries[name]["talks"] = []
        data = json.dumps(entries, indent=1)
    path = user_settings() / _DRAFTS
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not isinstance(read_json(path, _MAX_DRAFTS_BYTES), dict):
        path.replace(path.with_name(f"{_DRAFTS}.{time.time_ns()}"))  # someone's comments may be in it
    write_atomic(path, data)
    return not too_long
