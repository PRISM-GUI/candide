"""The definition of the name at the caret, read without leaving the file: "Show Definition Here". Held by the window, `w`: its pk_*
fields. UI thread."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future

from candide.core import navigation
from candide.core.files import read_regular
from candide.core.location import Location
from candide.ui.editor_lsp import answer_of, byte_position, is_outside
from candide.ui.server_looks import spans_of

_MAX_BYTES = 4 * 1024 * 1024


class PeekSide:
    def __init__(self, window, highlight: Callable[[str], str]):
        self.w = window
        self._highlight = highlight  # a path -> its language's name
        self._document = window.new_document("")
        self._from: Location | None = None
        self._shown: Location | None = None
        window.pk_close.observe(lambda _clicks: setattr(window.pk_popup, "open", False))
        window.pk_go.observe(lambda _clicks: self._go())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.pk_title),
                vb.code_editor(self._document, read_only=True, minimap=False),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.pk_close), vb.widget(w.pk_go))),
            )
        )

    def ask(self) -> None:
        here, name = self.w._going.name_at_caret()
        if here is None:
            return
        self.w.core.code_model.definition_async(here).add_done_callback(
            lambda future: self.w._post(lambda: self._found(here, name, future))
        )

    def _found(self, here: Location, name: str, future: Future) -> None:
        places = answer_of(future) or []
        target = navigation.toggle_target(here, places, places)
        if target is None:
            self.w.status.value = f"This is the definition of {name}" if places else "No definition found"
            return
        try:
            text = self._text_of(target.path)
        except (OSError, ValueError) as error:
            self.w.status.value = f"{target.path} cannot be shown: {error}"
            return
        self._from, self._shown = here, target
        self._document.set_language(self._highlight(target.path))
        self._document.set_text(text)
        self._document.jump_to(*byte_position(text, target.range.start), end=byte_position(text, target.range.end))
        self.w.pk_title.value = f"{name} \u2014 {target.path}:{target.range.start.line + 1}"
        self.w.pk_popup.open = True
        self._document.focus()
        if not is_outside(target.path):
            self._ask_colours(target, text)

    def _ask_colours(self, target: Location, text: str) -> None:
        documents = self.w.core.documents
        documents.open(target.path, lease=True)  # a language server says nothing of a file nobody opened

        def answered(done: Future) -> None:
            spans = spans_of(text.split("\n"), answer_of(done) or [])  # of a long file, not on the window's thread
            self.w._post(lambda: coloured(spans))

        def coloured(spans: list) -> None:
            documents.release(target.path)
            if target is self._shown:
                self._document.set_semantic_spans(spans)

        self.w.core.code_model.colours_async(target.path).add_done_callback(answered)

    def _text_of(self, path: str) -> str:
        opened = self.w.core.documents.get(path)
        if opened is not None:
            return opened.text
        data = read_regular(self.w.core.workspace.root / path, _MAX_BYTES, allow_symlink=is_outside(path))
        return data.decode("utf-8").replace("\r\n", "\n")

    def _go(self) -> None:
        self.w.pk_popup.open = False
        if self._shown is not None:
            self.w._going.jump_to(self._from, self._shown, "")
