"""What Candide offers to do for the user: one line above the files, one offer at a time: the oldest, or the one that answers
what the user just did. Refused, it is not
made again for this project, unless asked back from Set Up Tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from candide.core.refused import any_refused, forget, is_refused, refuse


class Offer(NamedTuple):
    key: str
    text: str
    button: str
    act: Callable[[], None]
    refusal: str = "Not for this project"
    kept: bool = True  # the refusal: False for what may be offered again the next time it makes sense
    refuse: Callable[[], None] = lambda: None  # what else the refusal does
    first: bool = False  # it answers what the user just did: shown before those that wait
    last: bool = False  # a mere convenience: shown after those that wait, also those that come after it


class Offers:
    """Logic thread. Held by the window, `w`: its of_* fields."""

    def __init__(self, window):
        self.w = window
        self._root = window.core.workspace.root
        self._waiting: dict[str, Offer] = {}  # the first is shown
        self._refused: dict[str, Offer] = {}  # what would be offered, had it not been refused
        window.of_yes.observe(lambda _clicks: self._accept())
        window.of_no.observe(lambda _clicks: self._refuse())

    def build(self, vb) -> None:
        w = self.w
        vb.visible_if(
            w.of_there,
            lambda: vb.hstack(lambda: (vb.widget(w.of_text), vb.widget(w.of_yes), vb.widget(w.of_no))),
        )

    def make(self, offer: Offer) -> None:
        if is_refused(self._root, offer.key):
            self._refused[offer.key] = offer
        else:
            self._waiting = {offer.key: offer, **self._waiting} | {offer.key: offer} if offer.first else {**self._waiting, offer.key: offer}
            self._waiting = dict(sorted(self._waiting.items(), key=lambda item: item[1].last))  # stable: the others keep their order
            self._show()

    def withdraw(self, key: str) -> None:
        """It was done otherwise, or makes no sense any more."""
        self._refused.pop(key, None)
        if self._waiting.pop(key, None) is not None:
            self._show()

    @property
    def any_refused(self) -> bool:
        return any_refused(self._root)

    def ask_back(self) -> None:
        """What the user said no to in this project is offered again."""
        forget(self._root)
        offers, self._refused = self._refused, {}
        for offer in offers.values():
            self.make(offer)

    def _show(self) -> None:
        offer = next(iter(self._waiting.values()), None)
        if offer is not None:
            self.w.of_text.value = offer.text
            self.w.of_yes.text = offer.button
            self.w.of_no.text = offer.refusal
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
        if (offer := self._taken()) is None:
            return
        offer.refuse()
        if offer.kept:
            refuse(self._root, offer.key)
            self._refused[offer.key] = offer
