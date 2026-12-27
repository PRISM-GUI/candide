"""The offer to have each commit of the project checked by pre-commit, in this copy, and what Git > Check the Changes as a Commit
asks. Logic thread. Held by the window, `w`: the offer is made once a session, when the Git side says something changed."""

from __future__ import annotations

from candide.plugins.commit_checks import SOURCE
from candide.ui.offers import Offer

KEY = "commit checks"
_OFFER = "This project checks each commit with pre-commit, which is not turned on in this copy"


class CommitChecksOffer:
    def __init__(self, window):
        self.w = window
        self._looked = False  # git is asked once a session, and runs on its own worker

    def look(self) -> None:
        """Something in the repository changed: the hook is offered, unless it is there already."""
        if self._looked:
            return
        self._looked = True
        self.w._git._submit(self._wanted, then=self._made)

    def choose(self) -> None:
        """The files changed since the last commit, or every file of the project, checked as a commit would check them."""
        changed = self.w._git.changed
        rows = [
            (f"The files changed since the last commit ({len(changed)})", lambda: self._run(changed)),
            ("Every file of the project", lambda: self._run(None)),
        ]
        self.w._quick.choose(rows, "Which files are checked, as a commit would check them?")

    def _wanted(self) -> bool:  # the Git side's worker: git runs there
        plugin = self.w.core.commit_checks
        return plugin is not None and plugin.is_wanted

    def _made(self, done) -> None:
        if not done.cancelled() and done.exception() is None and done.result():
            self.w._offers.make(Offer(KEY, _OFFER, "Turn On", self._turn_on, "No, thanks"))

    def _turn_on(self) -> None:
        self.w._run_command("commit_checks.turn_on", worker=self.w._installer)

    def _run(self, files: list[str] | None) -> None:
        asked = {} if files is None else {"files": files}
        self.w._run_command("commit_checks.run", worker=self.w.core.builder, **asked).add_done_callback(lambda _done: self.w._post(self.show_problems))

    def show_problems(self) -> bool:
        """Whether there are any."""
        there = any(fact.source == SOURCE for fact in self.w.core.facts.all("diagnostic"))
        if there:
            self.w._reveal_panel("problems")
        return there
