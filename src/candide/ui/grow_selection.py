"""Expand Selection and Shrink Selection: from the language server's answer when it has one, else by the text alone, each
caret on its own; and back through the same steps."""

from __future__ import annotations

import threading

from candide.core.location import Range
from candide.core.selection_steps import holds, wider
from candide.ui.editor_lsp import answer_of, byte_position, location_at

_PATIENCE = 0.6  # seconds a server has to answer; the text alone does then

Place = tuple[int, int]  # line, UTF-8 byte
Selection = tuple[Place, Place]  # where it starts, its caret
Offsets = tuple[int, int]


class GrowSelection:
    """Held by the window, `w`. A series goes on while the selections are those it made, in the same text."""

    def __init__(self, window):
        self.w = window
        self._steps: list[list[Selection]] = []  # the selections before each step
        self._made: tuple[str, str, list[Selection]] | None = None  # path, text and selections after the last one
        self._larger: list[list[Offsets]] = []  # what the server gave for each caret, the smallest first
        self._pressed = 0  # while the server is asked

    def expand(self) -> None:
        document = self._document()
        if document is None:
            return
        if self._goes_on(document):
            self._pressed += 1
            if self._pressed == 1:
                self._grow()
            return
        self._steps, self._larger, self._pressed = [], [], 1
        self._made = (self.w._path, document.text, document.selections)
        self._ask(self._made)

    def shrink(self) -> None:
        document = self._document()
        if document is not None and self._goes_on(document) and self._steps:
            self._select(document, self._steps.pop())

    def _document(self):
        return self.w._documents.get(self.w._path) if self.w._path else None

    def _goes_on(self, document) -> bool:
        return self._made == (self.w._path, document.text, document.selections)

    def _ask(self, asked: tuple[str, str, list[Selection]]) -> None:
        path, text, selections = asked
        if self.w.core.documents.get(path) is None:  # a library's file, which no server has open
            self._grow()
            return
        places = [location_at(path, text, *min(selection)).range.start for selection in selections]
        future = self.w.core.code_model.selection_ranges_async(path, places)
        late = threading.Timer(_PATIENCE, lambda: self.w._post(lambda: self._answered(asked, None)))
        late.daemon = True
        late.start()

        def done(future) -> None:
            late.cancel()
            self.w._post(lambda: self._answered(asked, answer_of(future)))

        future.add_done_callback(done)

    def _answered(self, asked: tuple, ranges: list[list[Range]] | None) -> None:
        if self._made is not asked or not self._pressed:  # too late, or another series
            return
        if ranges:
            self._larger = [[_offsets(asked[1], each) for each in chain] for chain in ranges]
        self._grow()

    def _grow(self) -> None:
        document, presses, self._pressed = self._document(), self._pressed, 0
        if document is None or not self._goes_on(document):
            return
        for _press in range(presses):
            path, text, selections = self._made
            grown = [self._grown(text, index, selection) for index, selection in enumerate(selections)]
            if grown == selections:
                return
            self._steps.append(selections)
            self._select(document, grown)

    def _grown(self, text: str, index: int, selection: Selection) -> Selection:
        now = tuple(sorted(_offset(text, place) for place in selection))
        known = self._larger[index] if index < len(self._larger) else []
        span = next((each for each in known if holds(each, now)), None) or wider(text, *now)
        return selection if span is None else (_place(text, span[0]), _place(text, span[1]))

    def _select(self, document, selections: list[Selection]) -> None:
        self._made = (self.w._path, document.text, selections)
        document.set_selections(selections)


def _offsets(text: str, span: Range) -> Offsets:
    return _offset(text, byte_position(text, span.start)), _offset(text, byte_position(text, span.end))


def _offset(text: str, place: Place) -> int:
    lines = text.split("\n")
    if place[0] >= len(lines):
        return len(text)
    before = lines[place[0]].encode()[: place[1]].decode(errors="ignore")
    return sum(len(line) + 1 for line in lines[: place[0]]) + len(before)


def _place(text: str, offset: int) -> Place:
    line_start = text.rfind("\n", 0, offset) + 1
    return text.count("\n", 0, offset), len(text[line_start:offset].encode())
