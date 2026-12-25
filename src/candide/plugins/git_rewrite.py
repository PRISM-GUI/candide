"""A commit of the branch, not only the last, given another message, joined with others before it, moved by one, or taken out.
Git's own rebase does it, from a list of steps written here: its conflicts are those of any rebase."""

from __future__ import annotations

import dataclasses
import pathlib
import shlex
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass

from candide.plugins.git import HOOK_SECONDS, Git
from candide.plugins.git_answers import plain
from candide.plugins.git_commits import GitCommits
from candide.plugins.git_log import _named

MESSAGE, JOIN, OLDER, NEWER, REMOVE = "message", "join", "older", "newer", "remove"
_FROM_THE_ONE_BEFORE = (JOIN, OLDER)
_MOST_COMMITS = 1000
_FIRST, _LAST = "It is the first commit: there is none before it", "It is the last commit: there is none after it"
# Settings that would add steps to the list, refuse it, or move other branches. "whitespace": a line with "#" is no comment.
_OURS = {
    "commit.cleanup": "whitespace", "rebase.autoSquash": "false", "rebase.autoStash": "false", "rebase.missingCommitsCheck": "ignore",
    "rebase.rebaseMerges": "false", "rebase.updateRefs": "false",
}  # fmt: skip


@dataclass(frozen=True)
class Plan:
    action: str
    head: str  # the branch's last commit when it was made
    base: str  # what stays as it is, up to there; "" when the first commit changes
    commits: tuple[str, ...]  # those made again, the oldest first
    message: str  # to start from, for MESSAGE and JOIN
    pushed: bool  # a server has some of them
    joined: int = 2  # for JOIN, how many of the first ones become one


def steps(action: str, commits: tuple[str, ...], joined: int = 2) -> str:
    """Git's list; `commits` start with the one that changes first."""
    first, rest = commits[0], commits[1:]
    if action == MESSAGE:
        done = [f"reword {first}"]
    elif action == REMOVE:
        done = [] if rest else ["noop"]
    elif action == JOIN:
        done, rest = [f"pick {first}", *(f"squash {sha}" for sha in commits[1:joined])], commits[joined:]
    else:
        done, rest = [f"pick {rest[0]}", f"pick {first}"], rest[1:]
    return "".join(f"{step}\n" for step in [*done, *(f"pick {sha}" for sha in rest)])


class GitRewrite:
    def __init__(self, git: Git):
        self._git = git

    def plan(self, sha: str, action: str) -> Plan | str:
        """What it takes, or why it cannot be done."""
        (sha,) = _named(sha)
        if self._git._run(["git", "merge-base", "--is-ancestor", sha, "HEAD"])[0] != 0:
            return "This commit is not on the branch"
        head, before = self._read("rev-parse", "HEAD"), self._parent(sha)
        if action in _FROM_THE_ONE_BEFORE and not before:
            return _FIRST
        if action == NEWER and sha == head:
            return _LAST
        first = before if action in _FROM_THE_ONE_BEFORE else sha
        base = self._parent(first)
        again = [f"{base}..HEAD"] if base else ["HEAD"]
        if self._read("rev-list", "--count", "--merges", *again) != "0":
            return "There is a merge from this commit on: git would take its history apart"
        commits = tuple(self._read("rev-list", "--reverse", "--topo-order", *again).split())
        if len(commits) > _MOST_COMMITS:
            return f"{len(commits)} commits would have to be made again"
        if action == REMOVE and not base and len(commits) == 1:
            return "It is the only commit"
        said = {MESSAGE: [sha], JOIN: [first, sha]}.get(action, [])
        return Plan(action, head, base, commits, self._messages(said), GitCommits(self._git).pushed(first))

    def plan_join(self, one: str, other: str) -> Plan | str:
        """The commits from one of them to the other made one, whichever is older."""
        (one,), (other,) = _named(one), _named(other)
        older = one if self._git._run(["git", "merge-base", "--is-ancestor", one, other])[0] == 0 else other
        plan = self.plan(older, MESSAGE)
        newer = other if older == one else one
        if isinstance(plan, str):
            return plan
        if newer not in plan.commits:
            return "They are not both on the branch"
        joined = plan.commits.index(newer) + 1
        if joined < 2:
            return "It takes two commits"
        return dataclasses.replace(plan, action=JOIN, joined=joined, message=self._messages(plan.commits[:joined]))

    def _messages(self, commits: Iterable[str]) -> str:
        return "\n\n".join(self._read("log", "-1", "--no-show-signature", "--format=%B", each) for each in commits)

    def do(self, plan: Plan, message: str = "") -> tuple[bool, str]:
        if plan.action in (MESSAGE, JOIN) and not message.strip():
            return False, "A commit needs a message"
        if self._read("rev-parse", "HEAD") != plan.head:
            return False, "Another commit was made meanwhile: nothing was changed"
        with tempfile.TemporaryDirectory(prefix="candide-rebase-", ignore_cleanup_errors=True) as folder:
            editors = {
                "GIT_SEQUENCE_EDITOR": _writes(pathlib.Path(folder) / "steps", steps(plan.action, plan.commits, plan.joined)),
                "GIT_EDITOR": _writes(pathlib.Path(folder) / "message", message.strip() + "\n") if plan.message else ":",
            }
            settings = [word for name, value in _OURS.items() for word in ("-c", f"{name}={value}")]
            code, out, err = self._git._run(["git", *settings, "rebase", "-i", plan.base or "--root"], HOOK_SECONDS, editors)
        return code == 0, f"Done: “…” above the changes takes it back (it was at {plan.head[:10]})" if code == 0 else plain(out + err)

    def _parent(self, sha: str) -> str:
        """The first, "" without one."""
        code, out, _ = self._git._run(["git", "rev-parse", "--verify", "-q", f"{sha}^"])
        return out.strip() if code == 0 else ""

    def _read(self, *arguments: str) -> str:
        code, out, err = self._git._run(["git", *arguments])
        if code != 0:
            raise RuntimeError(err.strip() or f"git {arguments[0]} exited with code {code}")
        return out.strip()


def _writes(file: pathlib.Path, text: str) -> str:
    """An editor, for git's shell, that puts `text` in the file it is given."""
    file.write_text(text, encoding="utf-8", newline="")
    return f"cp {shlex.quote(file.as_posix())}"
