"""What agents and the console ask of git beyond the everyday loop."""

from __future__ import annotations

from candide.plugins.git import Git
from candide.plugins.git_branches import MERGE, REBASE, GitBranches, WentApart


class GitTools:
    def __init__(self, core, git: Git):
        self._git = git
        core.commands.command("git.pull", mutating=True)(self.pull)

    def pull(self, how: str = "") -> tuple[bool, str]:
        """Bring the upstream's commits into the branch. `how`: "merge" or "rebase", needed when both have commits of
        their own and git is not set to one: ask the user which."""
        if how not in ("", MERGE, REBASE):
            raise ValueError(f'how is "{MERGE}", "{REBASE}" or "": {how!r}')
        try:
            return GitBranches(self._git).pull(how)
        except WentApart as apart:
            return False, f'{apart}. Ask the user, then call git.pull with how="{MERGE}" or how="{REBASE}"'
