"""The last thing done here to the branches and tags, taken back: a branch deleted, commits joined, a merge, a reset. What
git kept of it is found by where each branch was before."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from candide.plugins.git import Git
from candide.plugins.git_answers import plain
from candide.plugins.git_commits import GitCommits

KEEP = "keep"  # files follow, unless one with changes is in the way
PULLED = "a pull"
_FORMAT = "%(refname)%00%(objectname)%00%(upstream:remotename)%00%(upstream:remoteref)"


@dataclass(frozen=True)
class Place:
    """Where a branch or a tag is, "" when it is not there, and what the branch follows on a server."""

    sha: str = ""
    remote: str = ""
    follows: str = ""


@dataclass(frozen=True)
class Done:
    words: str  # what was done, for the menu
    how: str  # KEEP, or the kind of reset (soft, mixed) that takes it back
    before: dict[str, Place]  # by full name, those that moved only
    after: dict[str, Place]


class GitUndo:
    """Held by the git side. `last` is written by its worker thread, one action at a time."""

    def __init__(self) -> None:
        self.last: Done | None = None

    def doing(self, git: Git, words: str, how: str, action: Callable[..., tuple[bool, str]], *args) -> tuple[bool, str]:
        """`action(*args)`, kept to be taken back when it moved a branch or a tag."""
        before = _places(git)
        ok, said = action(*args)
        after = _places(git)
        moved = [ref for ref in before | after if before.get(ref, Place()).sha != after.get(ref, Place()).sha]
        if ok and moved:
            self.last = Done(words, how, {ref: before.get(ref, Place()) for ref in moved}, {ref: after.get(ref, Place()) for ref in moved})
        return ok, said

    def take_back(self, git: Git, done: Done) -> tuple[bool, str]:
        now = _places(git)
        if any(now.get(ref, Place()).sha != place.sha for ref, place in done.after.items()):
            self.last = None
            return False, f"Not taken back: more was done since ({done.words})"
        here = _checked_out(git)
        if here in done.before:
            if (refused := _go_back(git, done, here)) is not None:
                return refused
        others = [ref for ref in done.before if ref != here]
        for ref in others:
            _put_back(git, ref, done.before[ref], done.after[ref])
        self.last = None
        return True, f"Taken back: {done.words}{_said_of_server(git, done, here)}"


def _go_back(git: Git, done: Done, here: str) -> tuple[bool, str] | None:
    """The branch that is checked out, and its files; what git said when it could not."""
    if not done.before[here].sha:
        return False, "It is the branch that is checked out"
    ok, said = git._action(["git", "reset", "-q", f"--{done.how}", done.before[here].sha])
    if ok:
        return None
    return False, "Files with changes are in the way: commit them or set them aside first" if done.how == KEEP else plain(said)


def _put_back(git: Git, ref: str, was: Place, now: Place) -> None:
    """Refused by git when it moved in this instant."""
    ok, said = git._action(["git", "update-ref", ref, was.sha, now.sha] if was.sha else ["git", "update-ref", "-d", ref, now.sha])
    if not ok:
        raise RuntimeError(plain(said))
    if was.remote and was.follows:  # git forgets it with the branch
        name = ref.removeprefix("refs/heads/")
        git._action(["git", "config", f"branch.{name}.remote", was.remote])
        git._action(["git", "config", f"branch.{name}.merge", was.follows])


def _said_of_server(git: Git, done: Done, here: str) -> str:
    if done.words == PULLED:
        return ". The next pull brings it again"
    left = done.after[here].sha if here in done.after else ""
    return ". The server has what was taken back: the next push has to replace it there" if left and GitCommits(git).pushed(left) else ""


def _checked_out(git: Git) -> str:
    """The branch's full name; "HEAD" without one."""
    code, out, _ = git._run(["git", "symbolic-ref", "-q", "HEAD"])
    return out.strip() if code == 0 else "HEAD"


def _places(git: Git) -> dict[str, Place]:
    _, out, _ = git._run(["git", "for-each-ref", f"--format={_FORMAT}", "refs/heads", "refs/tags"])
    places = {ref: Place(*rest) for ref, *rest in (line.split("\0") for line in out.splitlines())}
    if _checked_out(git) == "HEAD":
        places["HEAD"] = Place(git._run(["git", "rev-parse", "--verify", "-q", "HEAD"])[1].strip())
    return places
