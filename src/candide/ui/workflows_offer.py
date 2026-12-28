"""The offer to install actionlint, which finds the mistakes of a GitHub workflow as one types it. Logic thread. Held by the
window, `w`: it is made when a workflow is shown, and withdrawn when none is open any more, or the program is there."""

from __future__ import annotations

from candide.core.workflow_checks import is_workflow
from candide.ui.offers import Offer

KEY = "workflows"
_OFFER = "Mistakes in this workflow can be shown as you type, by actionlint, a small free program. Candide can install it for itself"


class WorkflowsOffer:
    def __init__(self, window):
        self.w = window
        self._seen: set[str] = set()  # asked about once: this is called at each letter

    def look(self, path: str | None) -> None:
        """A workflow shown in the editor is offered the program."""
        if path is None or not is_workflow(path):
            return
        if not self._wanted():
            self.w._offers.withdraw(KEY)  # installed meanwhile, another way
            return
        if path in self._seen:
            return
        self._seen.add(path)
        self.w._offers.make(Offer(KEY, _OFFER, "Install", self._install, "No, thanks", first=True))

    def forget(self, path: str) -> None:
        """A tab closed: the offer goes with the last workflow."""
        self._seen.discard(path)
        if not self._open():
            self.w._offers.withdraw(KEY)

    def _wanted(self) -> bool:
        plugin = self.w.core.workflows
        return plugin is not None and plugin.is_wanted

    def _open(self) -> bool:
        return any(is_workflow(path) for path in self.w.open_files.to_list())

    def _install(self) -> None:
        self.w._run_command("workflows.install", worker=self.w._installer).add_done_callback(lambda _done: self.w._post(self._installed))

    def _installed(self) -> None:
        self.w._offers.withdraw(KEY)
