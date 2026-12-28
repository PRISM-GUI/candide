"""Go to where a name is defined, declared or used; back and forward between the places one was at.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import functools
import os

from candide.core import navigation
from candide.ui.editor_lsp import answer_of, is_outside, location_at
from candide.ui.search import Hit, use_label


class Going:
    def __init__(self, window):
        self.w = window

    def go_to_definition(self) -> None:
        if not self.w._notebooks.go_to_definition():
            self.toggle_from(self.w._caret_location())

    def followed(self, path: str, at: tuple[int, int]) -> None:
        """Ctrl+click: the editor moved the caret to `at`; go where F12 would."""
        current = self.w.core.documents.get(path)
        if current is not None:
            self.toggle_from(location_at(path, current.text, *at))

    def toggle_from(self, here) -> None:
        """To the definition, or from the definition to the declaration. Both asked at once."""
        if here is None:
            return
        definitions = self.w.core.code_model.definition_async(here)
        declarations = self.w.core.code_model.declaration_async(here)
        definitions.add_done_callback(
            lambda _: declarations.add_done_callback(
                lambda _: self.w._post(
                    lambda: self.jump_to(
                        here,
                        navigation.toggle_target(
                            here,
                            answer_of(definitions) or [],
                            answer_of(declarations) or [],
                        ),
                        "No definition found",
                    )
                )
            )
        )

    def go_to_declaration(self) -> None:
        here = self.w._caret_location()
        if here is None:
            return
        self.w.core.code_model.declaration_async(here).add_done_callback(
            lambda future: self.w._post(
                lambda: self.jump_to(
                    here,
                    next(iter(answer_of(future) or []), None),
                    "No declaration found",
                )
            )
        )

    def jump_to(self, here, target, missing: str) -> None:
        if target is None:
            self.w.status.value = missing
            return
        if here is not None:
            self.w._jumps.jumped(here)
        self.show_location(target)

    def show_location(self, target) -> None:
        if self.w._notebooks.go_to_code(target):
            return
        path = os.path.normpath(self.w.core.workspace.root / target.path) if is_outside(target.path) else target.path
        self.w._open(path)
        opened = self.w.core.documents.get(path)
        key = opened.path if opened is not None else path
        if key in self.w._documents:
            self.w._select(key, self.w._documents[key].text, target.range)
        elif self.w._notebooks.has(path):
            self.w._notebooks.go_to_line(path, target.range.start.line)

    def go_back(self) -> None:
        target = self.w._jumps.back(self.w._here())
        if target is not None:
            self.show_location(target)

    def go_forward(self) -> None:
        target = self.w._jumps.forward(self.w._here())
        if target is not None:
            self.show_location(target)

    def note_edit(self, path: str) -> None:
        if path in self.w._documents:
            document = self.w._documents[path]
            self.w._edited_places.edited(path, *document.caret, document.text.count("\n") + 1)

    def go_to_last_edit(self) -> None:
        here = self.w._here()
        place = self.w._edited_places.back(self.w._path, here.range.start.line if here is not None and here.path == self.w._path else -1)
        if place is None:
            self.w.status.value = "Nothing was edited yet"
            return
        path, line, byte = place
        if here is not None:
            self.w._jumps.jumped(here)
        self.w._open(path)
        if path in self.w._documents:
            self.w._documents[path].jump_to(line, byte)

    def name_at_caret(self) -> tuple:
        """Its place and itself, in a file or a notebook's cell."""
        return self.w._notebooks.name_at_caret() or (self.w._caret_location(), self.w._renaming.word_at_caret())

    def find_references(self) -> None:
        here, name = self.name_at_caret()
        if here is None:
            return
        self.w.status.value = f"Looking for the uses of {name}\u2026"
        self.w.core.code_model.references_async(here).add_done_callback(
            lambda future: self.w._post(lambda: self.references_found(here, name, future))
        )

    def references_found(self, here, name: str, future) -> None:
        """A list to pick from; in the Search panel for who went on working, since a server can take many seconds."""
        places = [
            place for place in self.w._notebooks.once(answer_of(future) or []) if not is_outside(place.path)
        ]
        if not places:
            self.w.status.value = f"No use of {name} found"
            return
        said = f"{len(places)} use{'s' if len(places) > 1 else ''} of {name}"
        hits = [self.hit_at(place) for place in places]
        in_cells = [self.w._notebooks.said_of(place) for place in places]
        # simplify: the Search panel opens files, not cells: a list with cells is only the one to pick from
        keep = None if any(in_cells) else functools.partial(self.w._search.show_places, hits, said)
        if keep is not None and (self.w.quick_open.open or self.name_at_caret()[0] != here):
            keep()
            self.w.status.value = f"{said}: in the Search panel"
            return
        self.w.status.value = said
        rows = [
            (cell or use_label(hit), functools.partial(self.jump_to, here, place, ""))
            for cell, hit, place in zip(in_cells, hits, places)
        ]
        self.w._quick.choose(rows + ([("Show them in the Search panel", lambda: self.show_places(keep))] if keep else []), said)

    def show_places(self, keep) -> None:
        keep()
        self.w._reveal_panel("search")

    def hit_at(self, place) -> Hit:
        text = self.w._open_text(place.path)
        if text is None:
            try:
                text = (self.w.core.workspace.root / place.path).read_text(
                    encoding="utf-8"
                )
            except (OSError, UnicodeDecodeError):
                text = ""
        lines = text.splitlines()
        line = place.range.start.line
        return Hit(place.path, line, 0, lines[line] if line < len(lines) else "")

    def switch_header_source(self) -> None:
        here = self.w._caret_location()
        if here is None:
            return
        self.w.core.code_model.switch_source_header_async(here.path).add_done_callback(
            lambda future: self.w._post(lambda: self.switched(here, answer_of(future)))
        )

    def switched(self, here, path: str | None) -> None:
        if path is None or is_outside(path):
            self.w.status.value = "No matching header or source"
            return
        self.w._jumps.jumped(here)
        self.w._open(path)
