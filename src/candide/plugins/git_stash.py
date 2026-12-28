"""Changes set aside for later, which is git's stash: put there with a name, looked at, taken back, dropped."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from candide.plugins.git import _NO_PROGRAMS, Git
from candide.plugins.git_answers import CONFLICTS, plain
from candide.plugins.git_model import seconds

_FORMAT = "%H%x00%ct%x00%gs"
# --no-show-signature: the list is a log, which could run the program that checks signatures.
_LIST = ["git", "stash", "list", "-z", "--no-show-signature", f"--format={_FORMAT}"]
_NOTHING = "There is no change to set aside"
_GONE = "This is not set aside any more"
BY = "set aside"  # in the local history


@dataclass(frozen=True)
class Aside:
    sha: str
    name: str
    time: int


def parse_asides(raw: str) -> list[Aside]:
    """The newest first. Git writes `On main: its name`, or `WIP on main: 1234567 the last commit` without one."""
    fields = raw.split("\0")
    return [Aside(sha, name.partition(": ")[2] or name, seconds(time)) for sha, time, name in zip(*[iter(fields)] * 3)]


class GitStash:
    def __init__(self, git: Git):
        self._git = git

    def list(self) -> list[Aside]:
        code, out, err = self._git._run(_LIST)
        if code != 0:
            raise RuntimeError(err.strip() or "git stash list failed")
        return parse_asides(out)

    def set_aside(self, name: str, new_files: bool) -> tuple[bool, str]:
        """`new_files`: those git does not have yet too. The ignored ones stay."""
        ok, output = self._git._action(["git", "stash", "push", *(["-u"] if new_files else []), "-m", name])
        if ok and "No local changes to save" in output:
            return False, _NOTHING
        return ok, f"Set aside: {name}" if ok else plain(output)

    def take_back(self, sha: str) -> tuple[bool, str]:
        """With what was staged staged again, when git can."""
        if (place := self._place(sha)) is None:
            return False, _GONE
        if in_the_way := [path for path in self._new_files(sha) if (self._git.root / path).exists()]:
            return False, f"There is a {in_the_way[0]} here already: rename it or delete it first"  # git would take back half
        ok, output = self._git._action(["git", "stash", "pop", "--index", place])
        if not ok and "without --index" in output:
            ok, output = self._git._action(["git", "stash", "pop", place])
        if ok:
            return True, "Taken back"
        said = plain(output)
        return False, f"{said}. It stays set aside until you drop it" if said == CONFLICTS else said

    def diff(self, sha: str) -> str:
        code, out, err = self._git._run(["git", "stash", "show", "-p", "--include-untracked", *_NO_PROGRAMS, "--no-color", sha])
        if code != 0:
            raise RuntimeError(err.strip() or "git stash show failed")
        return out

    def texts(self, sha: str) -> dict[str, bytes]:
        """What each file of this folder was when it was set aside."""
        changed = self._names(["git", "diff", "--relative", "--name-only", "--no-renames", "-z", f"{sha}^1", sha])
        found = {path: self._git._run_bytes(["git", "show", *_NO_PROGRAMS, f"{sha}:./{path}"]) for path in changed}
        new = {path: self._git._run_bytes(["git", "show", *_NO_PROGRAMS, f"{sha}^3:./{path}"]) for path in self._new_files(sha)}
        return {path: data for path, (code, data, _) in {**found, **new}.items() if code == 0}  # not 0: it was deleted

    def elsewhere(self, sha: str) -> list[str]:
        """The files `texts` leaves out: the repository's that are not in this folder."""
        return self._git.elsewhere(f"{sha}^1", sha)

    def drop(self, sha: str) -> tuple[bool, str]:
        # simplify: git drops by place, not by hash. A stash made in a terminal within these milliseconds would go in its
        # place; the local history then has the wrong one. Upgrade: compare the hash it says and `git stash store` it.
        if (place := self._place(sha)) is None:
            return False, _GONE
        ok, output = self._git._action(["git", "stash", "drop", place])
        return ok, "Dropped" if ok else output

    def carry(self, name: str, go: Callable[[], tuple[bool, str]]) -> tuple[bool, str]:
        """`go()`, a checkout, with the changes out of its way, then back."""
        ok, said = self.set_aside(name, new_files=True)
        if not ok:
            return ok, said
        sha = self.list()[0].sha
        went, answer = go()
        back, said = self.take_back(sha)
        return (went and back), (said if went else answer) if back else said

    def _place(self, sha: str) -> str | None:
        return next((f"stash@{{{i}}}" for i, aside in enumerate(self.list()) if aside.sha == sha), None)

    def _new_files(self, sha: str) -> list[str]:
        """From this folder; git keeps them in a third parent."""
        if self._git._run(["git", "rev-parse", "--verify", "-q", f"{sha}^3"])[0] != 0:
            return []
        return self._names(["git", "ls-tree", "-r", "-z", "--name-only", f"{sha}^3"])

    def _names(self, argv: list[str]) -> list[str]:
        return [name for name in self._git._run(argv)[1].split("\0") if name]
