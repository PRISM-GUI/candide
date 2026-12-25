"""Branches brought together: a merge, a rebase, a pull when both sides moved, a push that replaces what was amended."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git import HOOK_SECONDS, Git
from candide.plugins.git_answers import plain
from candide.plugins.git_log import Branch, _named

MERGE, REBASE = "merge", "rebase"
_HOW = {MERGE: ["--no-rebase", "--ff", "--no-edit"], REBASE: ["--rebase"]}


class WentApart(RuntimeError):
    """The branch and its server's both have commits the other has not: only the user knows how to join them."""

    def __init__(self, branch: str, upstream: str, ahead: int, behind: int):
        super().__init__(f"{branch} and {upstream} went apart: {_commits(ahead)} only here, {_commits(behind)} only there")
        self.branch, self.upstream, self.ahead = branch, upstream, ahead


@dataclass(frozen=True)
class Replaced:
    """What the server's branch has that this one had and has no more: it was amended, undone or rebased."""

    upstream: str
    sha: str  # where the server's branch is
    commits: int
    remote: str
    ref: str  # the branch's full name there


def merge_message(branch: Branch, into: str) -> str:
    """As git writes it for a branch given by its short name."""
    kind = "remote-tracking branch" if branch.remote else "branch"
    return f"Merge {kind} '{branch.name}'" + ("" if into in ("main", "master") else f" into {into}")


class GitBranches:
    def __init__(self, git: Git):
        self._git = git

    def merge(self, branch: Branch) -> tuple[bool, str]:
        return self._run(["git", "merge", "-m", merge_message(branch, self._git.status().branch), *_named(branch.ref)])

    def rebase(self, onto: Branch) -> tuple[bool, str]:
        return self._run(["git", "rebase", *_named(onto.ref)])

    def pushed_since(self, onto: Branch) -> int:
        """How many commits a rebase onto `onto` makes again that a server has already."""
        (ref,) = _named(onto.ref)
        return self._count(f"{ref}..HEAD") - self._count("HEAD", "--not", ref, "--remotes")

    def pull(self, how: str = "") -> tuple[bool, str]:
        """MERGE or REBASE; "": as git is set to, else only when that needs no choice. Raises WentApart."""
        if how:
            return self._run(["git", "pull", *_HOW[how]])
        if self._says_how():
            return self._run(["git", "pull", "--no-edit"])
        ok, output = self._git.fetch()
        if not ok:
            return ok, output
        status = self._git.status()
        if status.ahead and status.behind:
            raise WentApart(status.branch, status.upstream, status.ahead, status.behind)
        if not status.upstream:
            return False, plain("There is no tracking information")
        return self._run(["git", "merge", "--ff-only", "@{u}"])

    def always(self, how: str) -> None:
        """For the pulls of this project from now on, those of a terminal too."""
        self._git._action(["git", "config", "pull.rebase", "true" if how == REBASE else "false"])

    def replaced(self) -> Replaced | None:
        """None when the push loses nothing, or when it would lose what others did: git then refuses it."""
        status = self._git.status()
        if not status.upstream or not status.behind:
            return None
        sha = self._git._run(["git", "rev-parse", "@{u}"])[1].strip()
        been_at = self._git._run(["git", "log", "-g", "--no-show-signature", "--format=%H", f"refs/heads/{status.branch}", "--"])[1]
        where = self._git._run(["git", "for-each-ref", "--format=%(upstream:remotename)%00%(upstream:remoteref)", f"refs/heads/{status.branch}"])[1]
        remote, _, ref = where.strip().partition("\0")
        return Replaced(status.upstream, sha, status.behind, remote, ref) if sha in been_at.split() and remote and ref else None

    def replace(self, there: Replaced) -> tuple[bool, str]:
        """Unless the server's branch has moved since."""
        lease = f"--force-with-lease={there.ref}:{there.sha}"
        return self._run(["git", "push", lease, "--", there.remote, f"HEAD:{there.ref}"])

    def _says_how(self) -> bool:
        """Whether the user's settings, or the project's, tell a pull what to do when both sides moved."""
        names = r"^(pull\.(rebase|ff)|branch\..*\.rebase)$"
        return self._git._run(["git", "config", "--get-regexp", names])[0] == 0

    def _run(self, argv: list[str]) -> tuple[bool, str]:
        ok, output = self._git._action(argv, HOOK_SECONDS)
        return ok, output if ok else plain(output)

    def _count(self, *what: str) -> int:
        code, out, _ = self._git._run(["git", "rev-list", "--count", *what])
        return int(out) if code == 0 else 0


def _commits(count: int) -> str:
    return f"{count} commit{'s' if count > 1 else ''}"
