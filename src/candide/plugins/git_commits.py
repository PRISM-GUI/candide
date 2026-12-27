"""What is done to commits that are there: the last one amended or undone, any of them copied, taken back, tagged, or made
the branch's last."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git import HOOK_SECONDS, Git
from candide.plugins.git_answers import plain
from candide.plugins.git_log import _named

_FORMAT = "%H%x00%P%x00%B"
SOFT, MIXED, HARD = "soft", "mixed", "hard"


@dataclass(frozen=True)
class LastCommit:
    sha: str
    parents: tuple[str, ...]
    message: str
    pushed: bool  # a server's branch has it

    @property
    def subject(self) -> str:
        return self.message.partition("\n")[0]


class GitCommits:
    def __init__(self, git: Git):
        self._git = git

    def last(self) -> LastCommit | None:
        code, out, _ = self._git._run(["git", "log", "-1", "--no-show-signature", f"--format={_FORMAT}"])
        if code != 0:
            return None  # no commit yet
        sha, parents, message = out.split("\0")
        return LastCommit(sha, tuple(parents.split()), message.strip(), self.pushed(sha))

    def pushed(self, sha: str) -> bool:
        code, out, _ = self._git._run(["git", "for-each-ref", "--count=1", "--contains", sha, "refs/remotes"])
        return code == 0 and bool(out.strip())

    def commit_all(self, message: str) -> tuple[bool, str]:
        """Every change of the project's folder, new files too. Once a hook refused it nothing is staged, as before: the next commit
        would take the files as they were, not as they were put right since."""
        staged, said = self._git._action(["git", "add", "-A", "--", "."])
        done, said = self._git.commit(message) if staged else (staged, said)
        if staged and not done:
            self._git._action(["git", "reset", "-q", "--", "."])
        return done, said

    def amend(self, message: str, last: LastCommit) -> tuple[bool, str]:
        if not self._is_last(last):
            return False, "Another commit was made meanwhile: nothing was amended"
        return self._git._action(["git", "commit", "--amend", "-m", message], HOOK_SECONDS)

    def undo(self, last: LastCommit) -> tuple[bool, str]:
        """The branch goes back to the commit before; what `last` changed is staged."""
        if not self._is_last(last):
            return False, "Another commit was made meanwhile: nothing was undone"
        if len(last.parents) > 1:
            return False, "The last commit is a merge: in History, reset the branch to the commit before it"
        if not last.parents:
            return self._git._action(["git", "update-ref", "-d", "HEAD", last.sha])
        return self._git._action(["git", "reset", "--soft", last.parents[0]])

    def _is_last(self, last: LastCommit) -> bool:
        return self._git._run(["git", "rev-parse", "HEAD"])[1].strip() == last.sha


@dataclass(frozen=True)
class Leaving:
    """What the branch, or the user, no longer has after a reset to a commit."""

    commits: int  # of the branch, not in the one it goes to
    only_here: int  # of those, the ones on no other branch and on no server
    pushed: bool
    files: tuple[str, ...]  # whose text on the disk a hard reset replaces


class GitMoves:
    """What is done to the branch from a commit chosen in the history."""

    def __init__(self, git: Git):
        self._git = git

    def copy(self, sha: str, parents: int) -> tuple[bool, str]:
        if self._has(sha):
            return False, "This commit is on the branch already"
        return self._run(["git", "cherry-pick", *_first_parent(parents), *_named(sha)])

    def undo(self, sha: str, parents: int) -> tuple[bool, str]:
        if not self._has(sha):
            return False, "This commit is not on the branch"
        return self._run(["git", "revert", "--no-edit", *_first_parent(parents), *_named(sha)])

    def tag(self, name: str, sha: str) -> tuple[bool, str]:
        if name.startswith("-") or self._git._run(["git", "check-ref-format", f"refs/tags/{name}"])[0] != 0:
            return False, f"not a tag name: {name!r}"
        ok, output = self._git._action(["git", "tag", name, *_named(sha)])
        return ok, f"Tagged {name}: a push of its own sends it to the server" if ok else output

    def leaving(self, sha: str) -> Leaving:
        others = [f"--exclude={self._branch()}", "--branches", "--remotes", "--tags"]
        own = self._count(f"{sha}..HEAD")
        pushed = own - self._count("HEAD", "--not", sha, "--remotes")
        return Leaving(own, self._count("HEAD", "--not", sha, *others), pushed > 0, tuple(self._replaced(sha)))

    def reset(self, sha: str, how: str) -> tuple[bool, str]:
        """`how`: SOFT, MIXED or HARD."""
        was = self._git._run(["git", "rev-parse", "HEAD"])[1].strip()
        ok, output = self._git._action(["git", "reset", "-q", f"--{how}", *_named(sha)])
        return ok, f"It was at {was[:10]}: that commit has what is not here any more" if ok else plain(output)

    def _replaced(self, sha: str) -> list[str]:
        """Those with changes that are in no commit, and those git does not have that the commit has too."""
        changed = [change.path for change in self._git.status().files if change.kind != "untracked"]
        there = self._names(["git", "diff", "--relative", "--no-renames", "--name-only", "--diff-filter=A", "-z", "HEAD", sha])
        return changed + [path for path in there if path not in changed and (self._git.root / path).exists()]

    def _branch(self) -> str:
        return self._git._run(["git", "symbolic-ref", "-q", "--short", "HEAD"])[1].strip()

    def _has(self, sha: str) -> bool:
        return self._git._run(["git", "merge-base", "--is-ancestor", *_named(sha), "HEAD"])[0] == 0

    def _count(self, *what: str) -> int:
        code, out, _ = self._git._run(["git", "rev-list", "--count", *what])
        return int(out) if code == 0 else 0

    def _names(self, argv: list[str]) -> list[str]:
        return [name for name in self._git._run(argv)[1].split("\0") if name]

    def _run(self, argv: list[str]) -> tuple[bool, str]:
        ok, output = self._git._action(argv, HOOK_SECONDS)
        return ok, output if ok else plain(output)


def _first_parent(parents: int) -> list[str]:
    """Of a merge: what it brought in."""
    return ["-m", "1"] if parents > 1 else []
