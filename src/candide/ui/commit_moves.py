"""What a right click on a commit of the History tab does to the branch: copy it there, undo it, tag it, reset to it, change it."""

from __future__ import annotations

import functools

from candide.plugins.git_commits import HARD, MIXED, SOFT, GitMoves, Leaving
from candide.plugins.git_log import LoggedCommit
from candide.plugins.git_rewrite import JOIN, MESSAGE, NEWER, OLDER, REMOVE, GitRewrite, Plan
from candide.plugins.git_undo import KEEP
from candide.ui.git_view import after_discarding

UNDO, TAG, CHANGE = "Undo with a new commit (revert)", "Tag here…", "Change this commit…"
_CHANGES = {
    MESSAGE: "Change its message…",
    JOIN: "Join it with the one before it…",
    OLDER: "Move it before the one before it",
    NEWER: "Move it after the one after it",
    REMOVE: "Take it out of the branch…",
}
_DONE = {MESSAGE: "a message changed", OLDER: "a commit moved", NEWER: "a commit moved", REMOVE: "a commit taken out"}
_SERVER_HAS_IT = "The server has it already: the next push has to replace its branch, and whoever pulled it has to pull again."
_ON_NO_BRANCH = "(detached)"


def move_items(branch: str) -> list[str]:
    name = branch if branch and branch != _ON_NO_BRANCH else "here"
    return [f"Copy to {name} (cherry-pick)", UNDO, f"Reset {name} to this commit…", TAG, CHANGE]


def _some(count: int, what: str) -> str:
    return f"{count} {what}{'s' if count > 1 else ''}"


def pushed_question(branch: str) -> str:
    return (
        f"The server has commits that {branch} leaves. The next push has to replace its branch, and whoever pulled them "
        "has to pull again. Reset?"
    )


def hard_question(leaving: Leaving, lost: list[str]) -> str:
    """`lost`: files that the local history does not keep."""
    commits = f"{_some(leaving.commits, 'commit')} {'leave' if leaving.commits > 1 else 'leaves'} the branch" if leaving.commits else "No commit leaves the branch"
    which = "" if leaving.commits == leaving.only_here else f"{leaving.only_here} of them "
    alone = f", {which}on no other branch" if leaving.only_here else ""
    files = f"The changes to {_some(len(leaving.files), 'file')} go: {', '.join(leaving.files[:3])}{'…' if len(leaving.files) > 3 else ''}. " if leaving.files else ""
    server = " The server has some of these commits: the next push has to replace its branch." if leaving.pushed else ""
    return f"{commits}{alone}.{server} {files}{after_discarding(lost) if leaving.files or lost else 'No file has changes.'}"


class CommitMoves:
    """Held by the History tab; `side` is the git side. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self._plan: Plan | None = None  # whose message is being written
        window.cm_no.observe(lambda _clicks: setattr(window.cm_popup, "open", False))
        window.cm_yes.observe(lambda _clicks: self._message_given())
        window.cm_message.on_submit(lambda _text: self._message_given())

    def build_message(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.cm_title),
                vb.widget(w.cm_message),
                vb.widget(w.cm_note),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.cm_no), vb.widget(w.cm_yes))),
            )
        )

    def choose(self, label: str, commit: LoggedCommit) -> bool:
        """Whether the item `label` is one of these."""
        items = move_items(self._side.branch)
        acts = (self._copy, self._undo, self._pick_reset, self._ask_tag, self._pick_change)
        act = dict(zip(items, acts)).get(label)
        if act is not None:
            act(commit)
        return act is not None

    def _copy(self, commit: LoggedCommit) -> None:
        self._act("copy", commit.sha, len(commit.parents), undo=(f"{commit.sha[:7]} copied here", KEEP))

    def _undo(self, commit: LoggedCommit) -> None:
        self._act("undo", commit.sha, len(commit.parents), undo=(f"{commit.sha[:7]} undone", KEEP))

    def _ask_tag(self, commit: LoggedCommit) -> None:
        self._side.log.ask_name(f"New tag at {commit.sha[:7]}: {commit.subject}", lambda name: self._act("tag", name, commit.sha))

    def _pick_reset(self, commit: LoggedCommit) -> None:
        after = f"what came after {commit.sha[:7]}"
        self.w._quick.choose([
            (f"Keep {after}, staged (soft)", functools.partial(self._reset, commit.sha, SOFT)),
            (f"Keep {after}, as changes (mixed)", functools.partial(self._reset, commit.sha, MIXED)),
            (f"Lose {after}, and your changes (hard)…", functools.partial(self._reset, commit.sha, HARD)),
        ], f"Move the branch back to {commit.sha[:7]}: {commit.subject}")  # fmt: skip

    def _pick_change(self, commit: LoggedCommit) -> None:
        self.w._quick.choose(
            [(label, functools.partial(self._prepare, commit, action)) for action, label in _CHANGES.items()],
            f"{commit.sha[:7]}: {commit.subject}",
        )

    def _prepare(self, commit: LoggedCommit, action: str) -> None:
        if self._is_unsaved():
            return
        self._side.read(lambda git: GitRewrite(git).plan(commit.sha, action), functools.partial(self._prepared, commit))

    def join(self, one: LoggedCommit, other: LoggedCommit) -> None:
        """The two and those between, made one commit."""
        if not self._is_unsaved():
            self._side.read(lambda git: GitRewrite(git).plan_join(one.sha, other.sha), functools.partial(self._prepared, other))

    def _is_unsaved(self) -> bool:
        """Whether a file has edits that git would not see; says so."""
        unsaved = next(iter(sorted(self.w._modified)), None)
        if unsaved is not None:
            self.w.status.value = f"Save {unsaved} first"
        return unsaved is not None

    def _prepared(self, commit: LoggedCommit, done) -> None:
        try:
            plan = done.result()
        except (RuntimeError, OSError) as error:
            plan = f"git: {error}"
        if isinstance(plan, str):
            self.w.status.value = plan
        elif plan.action in (MESSAGE, JOIN):
            self._ask_message(commit, plan)
        else:
            self._ask_move(commit, plan)

    def _ask_message(self, commit: LoggedCommit, plan: Plan) -> None:
        w, self._plan = self.w, plan
        joined = plan.action == JOIN
        some = f"{plan.joined} commits" if plan.joined > 2 else "Two commits"
        w.cm_title.value = f"{some} become one, with this message" if joined else f"The message of {commit.sha[:7]}"
        w.cm_message.value = plan.message
        w.cm_note.value = _SERVER_HAS_IT if plan.pushed else ""
        w.cm_yes.text = "Join" if joined else "Change"
        w.cm_popup.open = True
        w.cm_message.focus()

    def _message_given(self) -> None:
        if self._plan is None or not self.w.cm_message.value.strip():
            self.w.cm_note.value = "A commit needs a message"
            return
        self.w.cm_popup.open = False
        plan, self._plan = self._plan, None
        self._change(plan, self.w.cm_message.value)

    def _ask_move(self, commit: LoggedCommit, plan: Plan) -> None:
        known = [_SERVER_HAS_IT] if plan.pushed else []
        if plan.action == REMOVE:
            gone = f"Take “{commit.subject}” out of {self._side.branch}? What it changed goes from your files too."
            self._side.ask(" ".join([gone, *known]), "Take Out", functools.partial(self._change, plan))
        elif known:
            self._side.ask(f"{_SERVER_HAS_IT} Move it?", "Move", functools.partial(self._change, plan))
        else:
            self._change(plan)

    def _change(self, plan: Plan, message: str = "") -> None:
        done = f"{plan.joined} commits joined" if plan.action == JOIN else _DONE[plan.action]
        self._side._act_named("do", plan, message, of=GitRewrite, undo=(done, KEEP))

    def _reset(self, sha: str, how: str) -> None:
        self._side.read(lambda git: GitMoves(git).leaving(sha), lambda done: self._ask_reset(sha, how, done.result()))

    def _ask_reset(self, sha: str, how: str, leaving: Leaving) -> None:
        branch = self._side.branch
        reset = functools.partial(self._act, "reset", sha, how, undo=(f"{branch} reset to {sha[:7]}", KEEP if how == HARD else how))
        if how == HARD:
            self._ask_hard(sha, branch, leaving, reset)
        elif leaving.pushed:
            self._side.ask(pushed_question(branch), "Reset", reset)
        else:
            reset()

    def _ask_hard(self, sha: str, branch: str, leaving: Leaving, reset) -> None:
        """Twice; the local history has the files before the first question."""
        if self._is_unsaved():
            return
        again = f"Really reset {branch} to {sha[:7]}? Git does not undo this."

        def held(lost: list[str]) -> None:
            ask_again = lambda: self.w._post(lambda: self._side.ask(again, "Lose them", reset))
            self._side.ask(hard_question(leaving, lost), "Reset", ask_again)

        self._side.hold(list(leaving.files), held, everywhere=True)

    def _act(self, name: str, *args, undo: tuple[str, str] | None = None) -> None:
        self._side._act_named(name, *args, of=GitMoves, undo=undo)
