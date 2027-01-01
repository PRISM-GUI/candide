"""Staging, for an agent: it asks nothing, as no file changes and a click undoes it, but where it would lose what only the
index has."""

from __future__ import annotations

from candide.plugins.git import Git
from candide.plugins.git_ongoing import GitOngoing

_BECAUSE = "asked because"


class Staging:
    def __init__(self, core, git: Git):
        self._git = git
        for call in (self.stage, self.unstage, self.stage_all, self.unstage_all):
            core.commands.command(f"git.{call.__name__}", asks=self.asks, shows=self.shown)(call)

    def stage(self, path: str) -> tuple[bool, str]:
        """Stage the file. To commit it, git.commit takes its path: no need to stage it first."""
        return self._git.stage(path)

    def unstage(self, path: str) -> tuple[bool, str]:
        """Unstage the file, leaving the work tree alone."""
        return self._git.unstage(path)

    def stage_all(self) -> tuple[bool, str]:
        """Stage every change and new file."""
        return self._git.stage_all()

    def unstage_all(self) -> tuple[bool, str]:
        """Unstage every change, leaving the work tree alone."""
        return self._git.unstage_all()

    def asks(self, _arguments: dict) -> bool:
        return bool(self._at_stake())

    def shown(self, arguments: dict) -> dict:
        because = self._at_stake()
        return {**arguments, _BECAUSE: because} if because else arguments

    def _at_stake(self) -> str:
        """What a change of the index could lose, "" for nothing. Of the whole repository, whatever file is named: a path can
        name a folder, and staging all goes beyond the one that is open."""
        try:
            status = self._git.status_of_all("--ignore-submodules=dirty")  # whatever the repository says to hide
            ongoing = GitOngoing(self._git).now(status.branch, status.upstream)
        except (OSError, RuntimeError) as error:
            return f"git cannot say what is staged: {error}"
        if ongoing is not None:
            return "a merge, a rebase or the like is under way"
        if files := [change.path for change in status.files if change.kind == "conflicted"]:
            return f"{files[0]} is in conflict, and staging says it is solved"
        # Neither the last commit nor the file on the disk has it.
        if files := [change.path for change in status.files if change.index not in ("", ".") and change.worktree != "."]:
            return f"only a part of {files[0]} is staged, or it changed since"
        return ""
