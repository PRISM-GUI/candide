"""The user's snippets: offered while one types, picked from a list, and the form that keeps one. Held by the window, `w`: its
sn_* fields. UI thread."""

from __future__ import annotations

import functools

from candide.core import snippets
from candide.core.snippets import Snippet
from candide.ui.context_menus import selected_text
from candide.ui.editor_lsp import completion_items, line_of

_NEW = "New Snippet\u2026"
_OF_SELECTION = "New Snippet from the Selection\u2026"
_ASKED = "Enter inserts one. A right click changes or removes it"
_EVERY = "Every language"


class SnippetsSide:
    def __init__(self, window):
        self.w = window
        self._changed: str | None = None  # the key of the one the form shows; None: a new one
        self._languages = {_EVERY: "", **{each.display_name: each.name for each in window.core.languages.all()}}
        window.sn_language.options = list(self._languages)
        window.sn_language.value = _EVERY
        window.sn_name.observe(lambda _text: self._check())
        window.sn_language.observe(lambda _label: self._check())
        window.sn_text.observe(lambda _text: self._check())
        window.sn_name.on_submit(lambda _text: self.save())
        window.sn_cancel.observe(lambda _clicks: setattr(window.sn_popup, "open", False))
        window.sn_save.observe(lambda _clicks: self.save())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.form(lambda: (vb.form_row("Name", w.sn_name), vb.form_row("In", w.sn_language))),
                vb.widget(w.sn_text),
                vb.widget(w.sn_note),
                vb.hstack(lambda: (vb.spacer(), vb.widget(w.sn_cancel), vb.enabled_if(w.sn_ready, lambda: vb.widget(w.sn_save)))),
            )
        )

    def offered(self, language: str | None, document, line: int, byte: int) -> list[tuple[str, str, str, bool]]:
        """For the editor's list, with the caret there."""
        if not (kept := self.w.core.snippets.all()):
            return []
        before = line_of(document.text, line).encode()[:byte].decode(errors="ignore")
        return completion_items(snippets.completions(kept, language, before))

    # Picking

    def choose(self) -> None:
        """The form at once while there is none for this file."""
        w = self.w
        document = w._documents.get(w._path)
        if document is None or w._refuse_library("edited here"):
            return
        w.core.snippets.reload()
        kept = snippets.for_language(w.core.snippets.all(), self.language_of(w._path))
        start, end = document.selection
        selected = selected_text(document.text, (start, end)) if start != end else ""
        make = functools.partial(self.show, text=snippets.from_code(selected, w._indents[w._path].width) if selected.strip() else "")
        if not kept:
            make()
            return
        rows = {f"{snippets.name_of(key)} \u2014 {snippets.shown(each.text)}": key for key, each in kept.items()}
        menus = {row: [("Change\u2026", functools.partial(self.show, key)), ("Remove", functools.partial(self.remove, key))] for row, key in rows.items()}
        put = [(row, functools.partial(self._put, key)) for row, key in rows.items()]
        w._quick.choose([*put, (_OF_SELECTION if selected.strip() else _NEW, make)], _ASKED, menus)

    def _put(self, key: str) -> None:
        snippet = self.w.core.snippets.all().get(key)
        if snippet is not None:
            self.w._at_caret(lambda document, _line: document.insert_snippet(snippet.text))

    def remove(self, key: str) -> None:
        self.w.core.snippets.forget(key)
        self.w.status.value = f"Removed the snippet {snippets.name_of(key)}"

    # The form

    def show(self, key: str | None = None, text: str = "") -> None:
        w = self.w
        kept = w.core.snippets.all().get(key) if key is not None else None
        language = kept.language if kept is not None else self.language_of(w._path) or ""
        self._changed = key
        w.sn_language.value = next((label for label, name in self._languages.items() if name == language), _EVERY)
        w.sn_name.value = snippets.name_of(key) if key is not None else ""
        w.sn_text.value = kept.text if kept is not None else text
        self._check()
        w.sn_popup.open = True
        w.sn_name.focus()

    def _key(self) -> str:
        return snippets.key_of(self.w.sn_name.value.strip(), self._languages.get(self.w.sn_language.value, ""))

    def _wrong(self) -> str:
        name = self.w.sn_name.value.strip()
        if name and not snippets.is_name(name):
            return "A name is one word: letters, digits, _ and -"
        if name and self._key() != self._changed and self._key() in self.w.core.snippets.all():
            return f"There is a snippet {name} already"
        return ""

    def _check(self) -> bool:
        w = self.w
        w.sn_note.value = self._wrong() or "${1:name} is a place to fill in, Tab goes to the next, and $0 is where the caret ends."
        w.sn_ready.value = not self._wrong() and bool(w.sn_name.value.strip() and w.sn_text.value.strip())
        return w.sn_ready.value

    def save(self) -> None:
        if not self._check():
            return
        w, name = self.w, self.w.sn_name.value.strip()
        w.core.snippets.keep(self._key(), Snippet(w.sn_text.value, self._languages[w.sn_language.value]), instead_of=self._changed)
        w.sn_popup.open = False
        w.status.value = f"Kept: type {name} to have it"

    def language_of(self, path: str | None) -> str | None:
        language = self.w.core.languages.for_path(path) if path is not None else None
        return language.name if language is not None else None
