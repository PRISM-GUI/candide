"""Go > Go to Implementation and Go to Type Definition: from a name to the functions that carry it out, or to the class of what it holds.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import functools

from candide.core.code_model import Kin
from candide.core.location import Position, Range
from candide.ui.search import use_label

# What is asked, what is said when there is none, what the list is called.
_ASKED: dict[str, tuple[Kin, str, str]] = {
    "Go to Implementation": ("implementation", "No implementation of {}", "Implementations of {}"),
    "Go to Type Definition": ("type_definition", "The type of {} is not defined in a file", "Types of {}"),
}


class OtherPlaces:
    def __init__(self, window):
        self.w = window

    def act(self, label: str) -> None:
        here, name = self.w._going.name_at_caret()
        if here is None:
            self.w.status.value = "Put the caret on a name first"
            return
        future = self.w.core.code_model.kin_async(here, _ASKED[label][0])
        future.add_done_callback(lambda done: self.w._post(lambda: self._found(label, here, name, done)))

    def _found(self, label: str, here, name: str, future) -> None:
        _what, missing, title = _ASKED[label]
        try:
            found = future.result()
        except Exception as error:
            self.w.status.value = f"{label} failed: {error}"
            return
        if found is None:
            self.w.status.value = f"{label}: this language's server does not know it"
            return
        places = self._elsewhere(here, list(self.w._notebooks.once(found)))
        if len(places) < 2:
            self.w._going.jump_to(here, next(iter(places), None), missing.format(name or "this"))
            return
        rows = [(self.w._notebooks.said_of(place) or use_label(self.w._going.hit_at(place)), functools.partial(self.w._going.jump_to, here, place, "")) for place in places]
        self.w._quick.choose(rows, title.format(name))

    @staticmethod
    def _elsewhere(here, places: list) -> list:
        """Servers tell the method one is on too: not a place to go to, unless it is the only one."""
        at = here.range.start
        others = [place for place in places if place.path != here.path or not _holds(place.range, at)]
        return others or places


def _holds(span: Range, at: Position) -> bool:
    return span.start.line == at.line and span.start.character <= at.character <= span.end.character
