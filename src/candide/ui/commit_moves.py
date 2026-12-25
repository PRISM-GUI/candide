"""What a right click on a commit of the History tab does to the branch: copy it there, undo it, tag it, reset to it."""

from __future__ import annotations

import functools

from candide.plugins.git_commits import HARD, MIXED, SOFT, GitMoves, Leaving
from candide.plugins.git_log import LoggedCommit
from candide.ui.git_view import after_discarding

UNDO, TAG = "Undo with a new commit (revert)", "Tag here…"
_ON_NO_BRANCH = "(detached)"


def move_items(branch: str) -> list[str]:
    name = branch if branch and branch != _ON_NO_BRANCH else "here"
    return [f"Copy to {name} (cherry-pick)", UNDO, f"Reset {name} to this commit…", TAG]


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

    def choose(self, label: str, commit: LoggedCommit) -> bool:
        """Whether the item `label` is one of these."""
        items = move_items(self._side.branch)
        acts = (self._copy, self._undo, self._pick_reset, self._ask_tag)
        act = dict(zip(items, acts)).get(label)
        if act is not None:
            act(commit)
        return act is not None

    def _copy(self, commit: LoggedCommit) -> None:
        self._act("copy", commit.sha, len(commit.parents))

    def _undo(self, commit: LoggedCommit) -> None:
        self._act("undo", commit.sha, len(commit.parents))

    def _ask_tag(self, commit: LoggedCommit) -> None:
        self._side.log.ask_name(f"New tag at {commit.sha[:7]}: {commit.subject}", lambda name: self._act("tag", name, commit.sha))

    def _pick_reset(self, commit: LoggedCommit) -> None:
        after = f"what came after {commit.sha[:7]}"
        self.w._quick.choose([
            (f"Keep {after}, staged (soft)", functools.partial(self._reset, commit.sha, SOFT)),
            (f"Keep {after}, as changes (mixed)", functools.partial(self._reset, commit.sha, MIXED)),
            (f"Lose {after}, and your changes (hard)…", functools.partial(self._reset, commit.sha, HARD)),
        ], f"Move the branch back to {commit.sha[:7]}: {commit.subject}")  # fmt: skip

    def _reset(self, sha: str, how: str) -> None:
        self._side.read(lambda git: GitMoves(git).leaving(sha), lambda done: self._ask_reset(sha, how, done.result()))

    def _ask_reset(self, sha: str, how: str, leaving: Leaving) -> None:
        branch = self._side.branch
        reset = functools.partial(self._act, "reset", sha, how)
        if how == HARD:
            self._ask_hard(sha, branch, leaving, reset)
        elif leaving.pushed:
            self._side.ask(pushed_question(branch), "Reset", reset)
        else:
            reset()

    def _ask_hard(self, sha: str, branch: str, leaving: Leaving, reset) -> None:
        """Twice; the local history has the files before the first question."""
        if (unsaved := next(iter(sorted(self.w._modified)), None)) is not None:
            self.w.status.value = f"Save {unsaved} first"
            return
        again = f"Really reset {branch} to {sha[:7]}? Git does not undo this."

        def held(lost: list[str]) -> None:
            ask_again = lambda: self.w._post(lambda: self._side.ask(again, "Lose them", reset))
            self._side.ask(hard_question(leaving, lost), "Reset", ask_again)

        self._side.hold(list(leaving.files), held, everywhere=True)

    def _act(self, name: str, *args) -> None:
        self._side._act_named(name, *args, of=GitMoves)
