"""The commit an agent asks for: one question, with the message, the files and what changed in them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from candide.core.commands import CALLER
from candide.plugins.git import HOOK_SECONDS, Git, named
from candide.plugins.git_answers import plain
from candide.plugins.git_model import FileChange, status_letter
from candide.plugins.git_patch import shown

_MOST_SHOWN = 60_000  # characters of the diff
_NEW = "untracked"


@dataclass(frozen=True)
class _Chosen:
    """What a commit takes."""

    changes: tuple[FileChange, ...]
    diff: str
    left: int = 0  # files that are staged and stay out of it


class Committing:
    def __init__(self, core, git: Git):
        self._git = git
        self._asked: dict[tuple, _Chosen] = {}  # what the user reads, until they answered
        core.commands.command("git.commit", mutating=True, shows=self._shown)(self.commit)

    def commit(self, message: str, paths: list[str] | None = None) -> tuple[bool, str]:
        """Commit `paths`, files or folders, as they are on the disk, new and deleted ones too: no need to stage them. What
        else is staged stays staged, and out of the commit. Without `paths`, what is staged. The user is asked once, with
        the message and the diff."""
        chosen = self._chosen(paths)
        if self._asked.pop(_key(message, paths), chosen) != chosen:
            return False, "The files changed while the user read the question, and nothing was committed: ask again"
        return self._git.commit(message) if paths is None else self._commit_only(message, chosen)

    def _shown(self, arguments: dict) -> dict:
        message, paths = arguments["message"], arguments.get("paths")
        chosen = self._asked[_key(message, paths)] = self._chosen(paths)
        files = "\n".join(f"{status_letter(change).replace('?', 'A')} {change.path}" for change in chosen.changes)
        stays = {"stays staged, not in this commit": f"{chosen.left} file{'s' if chosen.left > 1 else ''}"} if chosen.left else {}
        return {"message": message, **stays, "files": files, "diff": _cut(chosen.diff)}

    def _chosen(self, paths: list[str] | None) -> _Chosen:
        """ValueError when there is nothing to commit."""
        changes = [*(change for change in self._git.status().files if change.kind != _NEW), *self._new()]
        staged = [change for change in changes if change.index not in ("", ".")]
        if paths is None:
            elsewhere = [FileChange(f"{path} (outside of this folder)", "M", ".", "modified") for path in self._git.elsewhere("--cached")]
            if not staged and not elsewhere:
                raise ValueError("nothing is staged: name the files to commit in `paths`")
            return _Chosen((*staged, *elsewhere), self._diff("--no-relative", "--cached"))
        if idle := [path for path in paths if not any(_within(change, path) for change in changes)]:
            raise ValueError(f"nothing changed in {', '.join(idle)}")
        taken = tuple(change for change in changes if any(_within(change, path) for path in paths))
        if not taken:
            raise ValueError("`paths` names no file")
        return _Chosen(taken, self._diff_of(taken), sum(change not in taken for change in staged))

    def _new(self) -> list[FileChange]:
        """Each file of a new folder, where git's status has the folder alone."""
        return [FileChange(path, "", "", _NEW) for path in self._git.untracked()]

    def _diff_of(self, changes: Iterable[FileChange]) -> str:
        tracked = _paths(each for each in changes if each.kind != _NEW)
        new = [self._git.diff(each.path) for each in changes if each.kind == _NEW]
        return (self._diff("--relative", self._git._base(), "--", *map(named, tracked)) if tracked else "") + "".join(new)

    def _diff(self, *what: str) -> str:
        return shown(self._git._run_bytes(["git", "diff", "--no-ext-diff", "--no-textconv", "--no-color", *what])[1])

    def _commit_only(self, message: str, chosen: _Chosen) -> tuple[bool, str]:
        new = [named(change.path) for change in chosen.changes if change.kind == _NEW]
        if new:
            added, said = self._git._action(["git", "add", "--", *new])
            if not added:
                return False, said
        done, said = self._git._action(["git", "commit", "--only", "-m", message, "--", *map(named, _paths(chosen.changes))], HOOK_SECONDS)
        if new and not done:  # as before: a later commit would take them as they were
            self._git._action(["git", "reset", "-q", "--", *new])
        return done, said if done else plain(said)


def _key(message: str, paths: list[str] | None) -> tuple:
    return CALLER.get(), message, None if paths is None else tuple(paths)


def _paths(changes: Iterable[FileChange]) -> list[str]:
    """Of a renamed file, the old name too: it goes with the same commit."""
    return [path for change in changes for path in (change.old_path, change.path) if path]


def _within(change: FileChange, path: str) -> bool:
    folder = path.removeprefix("./").rstrip("/")
    return folder == "." or any(each == folder or each.startswith(f"{folder}/") for each in (change.path, change.old_path) if each)


def _cut(diff: str) -> str:
    left = len(diff) - _MOST_SHOWN
    return diff if left <= 0 else f"{diff[:_MOST_SHOWN]}\n… cut here: {left:,} more characters"
