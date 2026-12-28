"""The offer to get what the editor needs to know the names of a MicroPython board's modules, and complete them. Logic thread.
Held by the window, `w`: it is made when the window shows a file for the board, and withdrawn once the names are there."""

from __future__ import annotations

from candide.ui.offers import Offer

KEY = "board_names"
_OFFER = "The editor can know the names of the board's modules, and complete them: a small free download"


class NamesOffer:
    def __init__(self, window):
        self.w = window
        self._seen: set[str] = set()  # asked about once: this is called at each letter

    def look(self, path: str | None) -> None:
        """A Python file for the board shown in the editor is offered the names of its modules."""
        if path is None or path in self._seen or not path.endswith(".py"):
            return
        if not self._wanted():
            self.w._offers.withdraw(KEY)
        elif self.w.core.board_names.is_for_board(path):
            self._seen.add(path)
            self.w._offers.make(Offer(KEY, _OFFER, "Get Them", self._install, "No, thanks", first=True))

    def _wanted(self) -> bool:
        """A value the plugin keeps of its last look: nothing of the disk is read here."""
        plugin = self.w.core.micropython
        return plugin is not None and plugin.wants_names

    def _install(self) -> None:
        self.w._run_command("micropython.install_names", worker=self.w._installer).add_done_callback(lambda _done: self.w._post(self._installed))

    def _installed(self) -> None:
        """Once they did not come, they are offered again with the next look at a file."""
        self._seen.clear()
        if not self._wanted():
            self.w._offers.withdraw(KEY)
