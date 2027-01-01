"""The commit an agent asks for: one question, with the message, the files and what changed in them. What is committed is a tree
git wrote before the question, so it is to the byte what the user was asked about, whatever the files became meanwhile."""

from __future__ import annotations

import contextlib
import contextvars
import pathlib
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass

from candide.agents.asked import hidden_in, shown_name
from candide.core.commands import CALLER
from candide.plugins.git import HOOK_SECONDS, Git, named
from candide.plugins.git_answers import plain
from candide.plugins.git_ongoing import GitOngoing
from candide.plugins.git_patch import shown

_MOST_SHOWN = 60_000  # characters of the diff
# A repository may say to hide what changed in its submodules: the user reads it all the same.
_ALL_OF_IT = ("--no-relative", "--ignore-submodules=none", "--submodule=short")
_AGAIN = "nothing was committed: ask again"


@dataclass(frozen=True)
class _Wanted:
    message: str
    paths: tuple[str, ...] | None
    place: tuple[str, str, str]  # the last commit, the branch, and what is under way
    tree: str  # what the project becomes


# What the user reads, in the call that asks them: the question and the command run one after the other in its context, so two
# calls alike never take each other's.
_READ: contextvars.ContextVar[_Wanted | None] = contextvars.ContextVar("commit_read", default=None)


class Committing:
    def __init__(self, core, git: Git):
        self._git = git
        core.commands.command("git.commit", mutating=True, shows=self._shown)(self.commit)

    def commit(self, message: str, paths: list[str] | None = None) -> tuple[bool, str]:
        """Commit `paths`, files or folders, as they are on the disk, new and deleted ones too: no need to stage them. What
        else is staged stays staged, and out of the commit. Without `paths`, what is staged. The user is asked once, with
        the message and the diff."""
        wanted = _READ.get()
        _READ.set(None)
        if CALLER.get() is None:  # the user's own word: nobody was asked
            wanted = self._wanted(message, paths)
        if wanted is None or (wanted.message, wanted.paths) != (message, _frozen(paths)):
            return False, f"The user was not asked about this commit, and {_AGAIN}"
        if wanted.place != self._place():
            return False, f"The branch changed while the user read the question, and {_AGAIN}"
        return self._commit(wanted)

    def _shown(self, arguments: dict) -> dict:
        _READ.set(None)
        if hidden := hidden_in(arguments["message"]):
            raise ValueError(f"the message has {hidden}: write it without")
        wanted = self._wanted(arguments["message"], arguments.get("paths"))
        base = self._git._base()
        files = self._names(base, wanted.tree)
        if not files and not wanted.place[2]:  # a merge may end with nothing of its own
            raise RuntimeError(f"git does not say which files the commit has, and {_AGAIN}")
        left = [] if wanted.paths is None else [path for path in self._names("--cached", base) if path not in files]
        stays = {"stays staged, not in this commit": f"{len(left)} file{'s' if len(left) > 1 else ''}"} if left else {}
        listed = "\n".join(f"{letter} {shown_name(path)}" for path, letter in files.items())
        question = {"message": wanted.message, **stays, "files": listed, "diff": _cut(self._diff(base, wanted.tree))}
        _READ.set(wanted)  # last: a question that could not be made whole allows nothing
        return question

    def _wanted(self, message: str, paths: list[str] | None) -> _Wanted:
        """ValueError when there is nothing to commit."""
        place = self._place()
        if paths is None:
            tree = self._ran("write-tree")
        elif not paths:
            raise ValueError("`paths` names no file")
        elif place[2]:
            raise ValueError("a merge, a rebase or the like is under way: stage what it needs, then commit without `paths`")
        else:
            tree = self._tree_with(paths)
        if tree == self._ran("rev-parse", f"{self._git._base()}^{{tree}}") and not place[2]:
            raise ValueError("nothing is staged: name the files to commit in `paths`" if paths is None else f"nothing changed in {', '.join(paths)}")
        return _Wanted(message, _frozen(paths), place, tree)

    def _place(self) -> tuple[str, str, str]:
        status = self._git.status()
        ongoing = GitOngoing(self._git).now(status.branch, status.upstream)
        return self._git._run(["git", "rev-parse", "--verify", "-q", "HEAD"])[1].strip(), status.branch, ongoing.kind if ongoing else ""

    def _tree_with(self, paths: list[str]) -> str:
        """The last commit's, with these files as they are."""
        with self._index_of(self._git._base()) as index:
            self._ran("add", "-A", "--", *map(named, [*paths, *self._old_names(paths)]), index=index)
            return self._ran("write-tree", index=index)

    def _old_names(self, paths: list[str]) -> list[str]:
        """Of the files renamed to one of `paths`: that they are gone goes with the same commit."""
        return [change.old_path for change in self._git.status().files if change.old_path and any(_within(change.path, path) for path in paths)]

    def _commit(self, wanted: _Wanted) -> tuple[bool, str]:
        """From an index of its own: the user's has what is staged and not named, and is left alone by a commit that a hook refuses."""
        files = self._names(self._git._base(), wanted.tree)
        with self._index_of(wanted.tree) as index:
            self._git._run(["git", "update-index", "-q", "--refresh"], HOOK_SECONDS, index)  # else each file looks changed to a hook
            code, out, err = self._git._run(["git", "commit", "-m", wanted.message], HOOK_SECONDS, index)
        if code != 0:
            return False, plain(out + err)
        if wanted.paths is None and self._git._run(["git", "write-tree"])[1].strip() == wanted.tree:
            self._ran("reset", "-q")  # nothing was staged meanwhile
        elif wanted.paths is not None and files:
            self._ran("reset", "-q", "--", *(f":(top,literal){path}" for path in files))
        return True, out + err

    @contextlib.contextmanager
    def _index_of(self, tree: str) -> Iterator[dict[str, str]]:
        """The environment of a git that has an index of its own, with `tree` in it."""
        with tempfile.TemporaryDirectory(prefix="candide-") as folder:
            index = {"GIT_INDEX_FILE": str(pathlib.Path(folder) / "index")}
            self._ran("read-tree", tree, index=index)
            yield index

    def _names(self, *what: str) -> dict[str, str]:
        """The letter of each file that differs, by its path from the repository's top."""
        said = self._ran("diff", *_ALL_OF_IT, "--no-renames", "--name-status", "-z", *what).split("\0")
        return dict(zip(said[1::2], said[::2]))

    def _diff(self, *what: str) -> str:
        code, out, err = self._git._run_bytes(
            ["git", "diff", *_ALL_OF_IT, "--no-ext-diff", "--no-textconv", "--no-color", *what], HOOK_SECONDS
        )
        if code != 0:
            raise RuntimeError(err.decode("utf-8", "replace").strip() or "git cannot say what changed")
        return shown(out)

    def _ran(self, *arguments: str, index: dict[str, str] | None = None) -> str:
        """RuntimeError, with git's words, when it fails: nothing is asked nor committed on half an answer."""
        code, out, err = self._git._run(["git", *arguments], HOOK_SECONDS, index)
        if code != 0:
            raise RuntimeError(plain(err).strip() or f"git {arguments[0]} failed")
        return out.strip()


def _frozen(paths: list[str] | None) -> tuple[str, ...] | None:
    return None if paths is None else tuple(paths)


def _within(file: str, path: str) -> bool:
    folder = path.removeprefix("./").rstrip("/")
    return folder == "." or file == folder or file.startswith(f"{folder}/")


def _cut(diff: str) -> str:
    left = len(diff) - _MOST_SHOWN
    return diff if left <= 0 else f"{diff[:_MOST_SHOWN]}\n… cut here: {left:,} more characters"
