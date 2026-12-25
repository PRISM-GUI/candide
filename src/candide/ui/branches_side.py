"""The branch list, what a right click there offers, and what joins two branches: merge, rebase, pull and push. Git runs on the git side's worker."""

from __future__ import annotations

import functools

from candide.plugins.git import Git
from candide.plugins.git_branches import MERGE, REBASE, GitBranches, Replaced, WentApart
from candide.plugins.git_log import Branch, GitLog
from candide.plugins.git_undo import KEEP, PULLED, GitUndo
from candide.ui.branch_names import NamesSide
from candide.ui.clipboard import copy_text


def branch_label(branch: Branch) -> str:
    where = "  (on the server only)" if branch.remote else ""
    return f"{branch.name}{where}  {branch.subject}"


def pull_choices(apart: WentApart) -> list[tuple[str, str, bool]]:
    """What a pull may do when both sides moved: (what is shown, how, whether always)."""
    words = {
        MERGE: "Merge: one more commit joins both",
        REBASE: f"Rebase: your {'commits come' if apart.ahead > 1 else 'commit comes'} after those of {apart.upstream}",
    }
    now = [(text, how, False) for how, text in words.items()]
    return now + [(f"{how.capitalize()}, and always in this project", how, True) for how in words]


class BranchesSide:
    """Held by the git side, `side`. UI thread only."""

    def __init__(self, window, side):
        self.w, self._side = window, side
        self.names = NamesSide(window, side)
        window.git_pull.observe(lambda _clicks: self.pull())
        window.git_push.observe(lambda _clicks: self.push())
        window.git_branches.observe(lambda _clicks: self.pick())

    def pick(self) -> None:
        """The branches in the quick list: choosing one checks it out, a right click offers the rest."""
        self._side.read(lambda git: GitLog(git).branches(), self._offer)

    def pull(self, how: str = "", always: bool = False) -> None:
        self._say("git…")
        self._side.read(lambda git: _pulled(git, self._side._undo, how, always), self._pull_answered)

    def push(self) -> None:
        self._side.read(lambda git: GitBranches(git).replaced(), self._push)

    def _offer(self, future) -> None:
        try:
            branches = future.result()
        except (RuntimeError, OSError) as error:
            self._say(f"git: {error}")
            return
        current = next((branch.name for branch in branches if branch.current), "")
        others = {branch_label(branch): branch for branch in branches if not branch.current}
        rename = [(f"Rename {current}…", functools.partial(self.names.ask_rename, current))] if current else []
        self.w._quick.choose(
            [("New branch…", self._side.log.new_branch), *((label, functools.partial(self.check_out, branch)) for label, branch in others.items()), *rename],
            "Switch to a branch; a right click on one merges, renames or deletes it" if others else "This project has one branch",
            menus={label: self._items(branch, current) for label, branch in others.items()},
        )

    def offer(self, branch: Branch) -> None:
        """What a right click in the list offers, for one seen elsewhere."""
        self.w._quick.choose(self._items(branch, self._side.branch), branch.name)

    def _items(self, branch: Branch, current: str) -> list[tuple[str, object]]:
        join = [
            (f"Merge {branch.name} into {current}", functools.partial(self._act, "merge", branch, undo=(f"{branch.name} merged", KEEP))),
            (f"Rebase {current} onto {branch.name}", functools.partial(self._ask_rebase, current, branch)),
        ]
        elsewhere = [(f"Check out {branch.name}", functools.partial(self.check_out, branch)), *(join if current else [])]
        return [
            *(elsewhere if not branch.current else []),
            *self.names.items(branch),
            ("Copy its name", functools.partial(copy_text, branch.name)),
        ]

    def check_out(self, branch: Branch) -> None:
        self.go(branch.name, *(("track", branch) if branch.remote else ("switch", branch.name)))

    def go(self, where: str, how: str, *args) -> None:
        """A checkout: the method `how` of the log. Refused for the changes in its way, it is offered with them."""
        asides = self._side.asides
        asides.forget_offer()
        again = lambda: getattr(GitLog(self._side.git), how)(*args)
        self._side._act_named(how, *args, of=GitLog, refused=functools.partial(asides.refused, where, again))

    def _ask_rebase(self, current: str, onto: Branch) -> None:
        rebase = functools.partial(self._act, "rebase", onto, undo=(f"{current} rebased", KEEP))

        def counted(future) -> None:
            if (pushed := future.result()) > 0:
                some = f"{pushed} commits" if pushed > 1 else "A commit"
                question = (
                    f"{some} of {current} the server has already. A rebase makes them again: the next push has to "
                    "replace them there, and whoever pulled them has to pull again."
                )
                self._side.ask(question, "Rebase", rebase)
            else:
                rebase()

        self._side.read(lambda git: GitBranches(git).pushed_since(onto), counted)

    def _pull_answered(self, future) -> None:
        error = future.exception()
        if isinstance(error, WentApart):
            self._say(f"{error}: merge or rebase?")
            self.w._quick.choose([(text, functools.partial(self.pull, how, always)) for text, how, always in pull_choices(error)], f"{error}: merge or rebase?")
        else:
            self._side._acted(future)

    def _push(self, future) -> None:
        there: Replaced | None = future.result()
        if there is None:
            self._side._act_named("push")
            return
        some = f"{there.commits} commits" if there.commits > 1 else "a commit"
        question = (
            f"{there.upstream} still has {some} that you amended, undid or rebased here. Replace {'them' if there.commits > 1 else 'it'} "
            "there? What others pushed meanwhile is never replaced."
        )
        self._side.ask(question, "Replace", lambda: self._act("replace", there))

    def _act(self, name: str, *args, undo: tuple[str, str] | None = None) -> None:
        self._side._act_named(name, *args, of=GitBranches, undo=undo)

    def _say(self, text: str) -> None:
        self.w.status.value = text


def _pulled(git: Git, undo: GitUndo, how: str, always: bool) -> tuple[bool, str]:  # worker thread
    branches = GitBranches(git)
    if always:
        branches.always(how)
    return undo.doing(git, PULLED, KEEP, branches.pull, how)
