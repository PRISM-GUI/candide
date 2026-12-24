"""What Candide offers to do for the user: one line above the files, one offer at a time. Refused, it is not
made again for this project."""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from candide.core.refused import is_refused, refuse


class Offer(NamedTuple):
    key: str
    text: str
    button: str
    act: Callable[[], None]


class Offers:
    """Logic thread. Held by the window, `w`: its of_* fields."""

    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._waiting: dict[str, Offer] = {}  # the oldest is shown
        window.of_yes.observe(lambda _clicks: self._accept())
        window.of_no.observe(lambda _clicks: self._refuse())

    def build(self, vb) -> None:
        w = self.w
        vb.visible_if(
            w.of_there,
            lambda: vb.hstack(lambda: (vb.widget(w.of_text), vb.spacer(), vb.widget(w.of_yes), vb.widget(w.of_no))),
        )

    def make(self, offer: Offer) -> None:
        if not is_refused(self._root, offer.key):
            self._waiting[offer.key] = offer
            self._show()

    def withdraw(self, key: str) -> None:
        """It was done otherwise, or makes no sense any more."""
        if self._waiting.pop(key, None) is not None:
            self._show()

    def _show(self) -> None:
        offer = next(iter(self._waiting.values()), None)
        if offer is not None:
            self.w.of_text.value = offer.text
            self.w.of_yes.text = offer.button
        self.w.of_there.value = offer is not None

    def _taken(self) -> Offer | None:
        offer = next(iter(self._waiting.values()), None)
        if offer is not None:
            self.withdraw(offer.key)
        return offer

    def _accept(self) -> None:
        if (offer := self._taken()) is not None:
            offer.act()

    def _refuse(self) -> None:
        if (offer := self._taken()) is not None:
            refuse(self._root, offer.key)
