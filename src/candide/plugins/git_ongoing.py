"""What git is in the middle of (a merge, a rebase, a commit copied or taken back), whose each side of a conflict is, and
going on, skipping or giving up."""

from __future__ import annotations

import pathlib
import tempfile
from dataclasses import dataclass

from candide.core import notebook as nb
from candide.core.conflicts import FIRST, markers_left
from candide.core.files import write_bytes_atomic
from candide.core.notebook_merge import Kept, merged
from candide.plugins.git import HOOK_SECONDS, Git, named
from candide.plugins.git_answers import plain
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


def _texts(path: str, data: bytes) -> list[str]:
    """Where markers may be: in a notebook that can be read, the source of each cell."""
    if nb.is_notebook(path):
        try:
            return [nb.source_of(cell) for cell in nb.read(data).cells]
        except nb.NotANotebook:
            pass
    return [data.decode("utf-8", "replace")]


def _moved(count: int) -> str:
    return "1 cell was moved: it is at its new place" if count == 1 else f"{count} cells were moved: they are at their new places"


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
        if file.is_file() and any(map(markers_left, _texts(path, file.read_bytes()))):
            return False, f"{path} still has conflicts"
        return self._git._action(["git", "add", "-A", "--", named(path)])

    def merge_cells(self, path: str, sides: tuple[str, str]) -> tuple[bool, str]:
        """A notebook with the cells that each side changed; one that both did has the conflict in its source."""
        try:
            base, first, second = (self._version(path, stage) for stage in ("1", "2", "3"))
        except nb.NotANotebook as error:
            return False, f"{path} cannot be merged by cells: {error}"
        if first is None or second is None:
            return False, f"{path} is deleted on one side: take a side"
        done = merged(base, first, second, lambda *texts: self._merge_text(texts, sides))
        file = self._git.root / path
        write_bytes_atomic(file, nb.write(done.book), file.stat().st_mode & 0o777 if file.is_file() else 0o644)
        moved = f". {_moved(done.moved)}" if done.moved else ""
        beside = f"{moved}. Both changed more than text: the notebook says what was kept" if done.kept else moved
        if done.conflicts:
            cells = "1 cell that both sides changed has" if done.conflicts == 1 else f"{done.conflicts} cells that both sides changed have"
            return True, f"{path}: {cells} the two texts in it{beside}"
        return True, f"{path}: nothing is left to choose. Mark it as solved once you have looked at it{beside}"

    def kept_beside_cells(self, path: str) -> tuple[Kept, ...]:
        """What both sides of a notebook changed beside the cells' text, where merging it takes the first side's."""
        try:
            base, first, second = (self._version(path, stage) for stage in ("1", "2", "3"))
        except (nb.NotANotebook, RuntimeError):
            return ()
        return () if first is None or second is None else merged(base, first, second, lambda *texts: (texts[1], False)).kept

    def _version(self, path: str, stage: str) -> nb.Notebook | None:
        """What git keeps of a file in conflict: "1" what both sides had, "2" the first side, "3" the second."""
        if stage not in self._stages(path):
            return None
        code, data, error = self._git._run_bytes(["git", "cat-file", "blob", f":{stage}:./{path}"])
        if code != 0:
            raise RuntimeError(error.decode("utf-8", "replace").strip())
        if len(data) > nb.MOST_BYTES:
            raise nb.NotANotebook("it is too large")
        return nb.read(data)

    def _merge_text(self, texts: tuple[str, ...], sides: tuple[str, str]) -> tuple[str, bool]:
        base, first, second = texts
        with tempfile.TemporaryDirectory(prefix="candide-merge-", ignore_cleanup_errors=True) as folder:
            files = [pathlib.Path(folder) / name for name in ("first", "base", "second")]
            for file, text in zip(files, (first, base, second)):
                file.write_text(text, encoding="utf-8", errors="surrogatepass", newline="")
            labels = [word for label in (sides[0], "before both", sides[1]) for word in ("-L", label)]
            code, out, error = self._git._run_bytes(["git", "merge-file", "-p", *labels, *map(str, files)])
        if not 0 <= code < 128:
            raise RuntimeError(error.decode("utf-8", "replace").strip() or "git merge-file failed")
        return out.decode("utf-8", "surrogatepass"), code > 0

    def _stages(self, path: str) -> set[str]:
        _, out, _ = self._git._run(["git", "ls-files", "-u", "-z", "--", named(path)])
        return {entry.partition("\t")[0].split(" ")[-1] for entry in out.split("\0") if entry}

    def take(self, path: str, which: str) -> tuple[bool, str]:
        """The whole file of one side."""
        ours = which == FIRST
        if ("2" if ours else "3") not in self._stages(path):
            return self._git._action(["git", "rm", "-q", "-f", "--", named(path)])
        ok, said = self._git._action(["git", "checkout", "--ours" if ours else "--theirs", "--", named(path)])
        return self._git._action(["git", "add", "--", named(path)]) if ok else (ok, said)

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
