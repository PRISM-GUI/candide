"""What is done to commits that are there: the last one amended or undone."""

from __future__ import annotations

from dataclasses import dataclass

from candide.plugins.git import HOOK_SECONDS, Git

_FORMAT = "%H%x00%P%x00%B"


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
