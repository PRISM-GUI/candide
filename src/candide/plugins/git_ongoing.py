"""What git is in the middle of (a merge, a rebase, a commit copied or taken back), whose each side of a conflict is, and
going on, skipping or giving up."""

from __future__ import annotations

import pathlib
from dataclasses import dataclass

from candide.core.conflicts import FIRST, markers_left
from candide.plugins.git import HOOK_SECONDS, Git
from candide.plugins.git_model import FileChange

MERGE, REBASE, PICK, REVERT, PATCHES, ASIDE = "merge", "rebase", "cherry-pick", "revert", "am", "stash"
_MOST = 10_000  # characters of one of git's own small files


@dataclass(frozen=True)
class Ongoing:
    kind: str
    branch: str  # the user's
    other: str = ""  # what comes in: a branch, or a commit's short hash
    step: int = 0
    steps: int = 0

    @property
    def said(self) -> str:
        words = {
            MERGE: f"Merging {self.other} into {self.branch}",
            REBASE: f"Rebasing {self.branch} onto {self.other}",
            PICK: f"Copying commit {self.other} to {self.branch}",
            REVERT: f"Taking commit {self.other} back from {self.branch}",
            PATCHES: f"Applying patches to {self.branch}",
        }[self.kind]
        return f"{words}, {self.step} of {self.steps}" if self.steps > 1 else words

    @property
    def can_skip(self) -> bool:
        return self.kind != MERGE

    @property
    def sides(self) -> tuple[str, str]:
        """Whose the text above "=======" is, then the one below. In a rebase the user's commits come last."""
        yours = f"yours ({self.branch})"
        return {
            MERGE: (yours, f"theirs ({self.other})"),
            REBASE: (f"theirs ({self.other})", yours),
            PICK: (yours, f"theirs ({self.other})"),
            REVERT: (yours, f"the one without {self.other}"),
            PATCHES: (yours, "the patch's"),
            ASIDE: (yours, "what was set aside"),
        }[self.kind]


def set_aside(branch: str) -> Ongoing:
    """Git keeps no trace of changes taken back that meet others: conflicts, and nothing under way."""
    return Ongoing(ASIDE, branch)


def why(change: FileChange, sides: tuple[str, str]) -> str:
    """What is dimmed after a conflicted file that one side deleted: it has no marker."""
    gone = [whose for letter, whose in zip((change.index, change.worktree), sides) if letter == "D"]
    return f"deleted in {' and in '.join(gone)}" if gone else ""


class GitOngoing:
    def __init__(self, git: Git):
        self._git = git
        self._folder: pathlib.Path | None = None

    def now(self, branch: str, upstream: str = "") -> Ongoing | None:
        """`branch`, `upstream`: as the status says; a rebase's own are in its files."""
        for name in ("rebase-merge", "rebase-apply"):
            if (self._git_folder / name).is_dir():
                return self._rebase(name)
        for file, kind in (("MERGE_HEAD", MERGE), ("CHERRY_PICK_HEAD", PICK), ("REVERT_HEAD", REVERT)):
            if sha := self._line(file):
                other = self._name(sha, upstream) if kind == MERGE else sha[:7]
                return Ongoing(kind, branch, other)
        return None

    def go_on(self, ongoing: Ongoing) -> tuple[bool, str]:
        return self._step(ongoing, "--continue")

    def skip(self, ongoing: Ongoing) -> tuple[bool, str]:
        return self._step(ongoing, "--skip")

    def abort(self, ongoing: Ongoing) -> tuple[bool, str]:
        return self._step(ongoing, "--abort")

    def solved(self, path: str) -> tuple[bool, str]:
        """The file as it is now is what is wanted, or that it is gone."""
        file = self._git.root / path
        if file.is_file() and markers_left(file.read_bytes().decode("utf-8", "replace")):
            return False, f"{path} still has conflicts"
        return self._git._action(["git", "add", "-A", "--", path])

    def take(self, path: str, which: str) -> tuple[bool, str]:
        """The whole file of one side."""
        _, out, _ = self._git._run(["git", "ls-files", "-u", "-z", "--", path])
        stages = {entry.partition("\t")[0].split(" ")[-1] for entry in out.split("\0") if entry}
        ours = which == FIRST
        if ("2" if ours else "3") not in stages:
            return self._git._action(["git", "rm", "-q", "-f", "--", path])
        ok, said = self._git._action(["git", "checkout", "--ours" if ours else "--theirs", "--", path])
        return self._git._action(["git", "add", "--", path]) if ok else (ok, said)

    def _step(self, ongoing: Ongoing, how: str) -> tuple[bool, str]:
        ok, output = self._git._action(["git", ongoing.kind, how], HOOK_SECONDS)
        return ok, "" if ok else plain(output)

    @property
    def _git_folder(self) -> pathlib.Path:
        if self._folder is None:
            _, out, _ = self._git._run(["git", "rev-parse", "--absolute-git-dir"])
            self._folder = pathlib.Path(out.rstrip("\n"))
        return self._folder

    def _rebase(self, name: str) -> Ongoing:
        step, steps = ("msgnum", "end") if name == "rebase-merge" else ("next", "last")
        numbers = [int(text) if (text := self._line(f"{name}/{file}")).isdecimal() else 0 for file in (step, steps)]
        branch = self._line(f"{name}/head-name").removeprefix("refs/heads/")
        if (self._git_folder / name / "applying").exists():
            return Ongoing(PATCHES, branch or "this branch", "", *numbers)
        known = branch and not branch.startswith("detached")
        return Ongoing(REBASE, branch if known else "your commits", self._name(self._line(f"{name}/onto")), *numbers)

    def _line(self, file: str) -> str:
        """The first line of one of git's own files, "" without it."""
        try:
            with open(self._git_folder / file, encoding="utf-8", errors="replace") as opened:
                return opened.readline(_MOST).strip()
        except OSError:
            return ""

    def _name(self, sha: str, liked: str = "") -> str:
        """A branch that is at `sha`, `liked` first, else its short hash."""
        heads = ["refs/heads", "refs/remotes"]
        _, out, _ = self._git._run(["git", "for-each-ref", f"--points-at={sha}", "--format=%(refname)%00%(symref)", *heads])
        rows = (line.split("\0") for line in out.splitlines())
        names = [name.removeprefix("refs/heads/").removeprefix("refs/remotes/") for name, target in rows if not target]
        return liked if liked in names else next(iter(names), sha[:7])


def plain(output: str) -> str:
    """Git's answer in the pane's words, where git's own would not help."""
    if "CONFLICT" in output:
        return "There are conflicts: they are in the Changes tab"
    if "is now empty" in output or "nothing to commit" in output:
        return "Nothing is left of this commit: Skip goes on without it"
    return output
