"""What changes the code of a file: quick fixes, formatting, tables aligned, the edits a language server gives.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import functools
import logging

from candide.core import markdown_tables, text_edits
from candide.core.code_model import RENAME_COMMANDS, CommandError
from candide.core.edits import apply_edits, changed_span
from candide.core.files import save_text
from candide.core.project_changes import is_ours
from candide.ui.context_menus import selected_lines
from candide.ui.editor_keys import select, undone_apart
from candide.ui.editor_lsp import is_outside
from candide.ui.file_looks import is_markdown
from candide.ui.quick_open import distinct
from candide.ui.rename import by_file, uniform_ranges

_LOGGER = logging.getLogger(__name__)


class Changing:
    def __init__(self, window):
        self.w = window

    def edit_lines(self, what: str) -> None:
        if self.w._path in self.w._library:
            self.w.status.value = "This file is not the project's: it is not edited here"
        else:
            self.w._at_caret(lambda document, _line: document.edit_lines(what))

    def change_text(self, act: str) -> None:
        document = self.w._documents.get(self.w._path)
        if document is None or self.w._library_files.refuse_library("edited here"):
            return
        edits = text_edits.edits_of(act, document.text, document.selections)
        if not edits:
            self.w.status.value = "Select the lines to sort first" if act == "Sort Lines" else "Nothing to change here"
            return
        with undone_apart(document):
            for start, end, new in edits:
                document.replace(start, end, new)
        if len(edits) == 1:
            (start, _end, new), = edits
            select(document, [(start, text_edits.end_of(start, new))])

    def formatting(self, path: str, lines: tuple[int, int] | None = None):
        indent = self.w._indents[path]
        return self.w.core.code_model.formatting_async(path, indent.width, not indent.tabs, lines)

    def quick_fix(self) -> None:
        here = self.w._selected_location()
        if here is None:
            self.w.status.value = "Open a file first"
            return
        self.w.core.code_model.code_actions_async(here).add_done_callback(
            lambda future: self.w._post(lambda: self.fixes_found(here.path, future))
        )

    def fixes_found(self, path: str, future) -> None:
        try:
            actions = future.result()
        except Exception as error:
            _LOGGER.exception("quick fixes failed")
            self.w.status.value = f"Quick fixes failed: {error}"
            actions = []
        titles = distinct([action.title for action in actions])
        here = [*self.w._spelling.fixes(path), *self.w._tidy_fixes.fixes(path), *self.w._extract.fixes(path), *self.w._describe.fixes(path)] if path == self.w._path else []
        rows = [*here, *((title, functools.partial(self.apply_fix, path, action)) for title, action in zip(titles, actions))]
        if rows:
            self.w._quick.choose(rows, "Fix it how?")
        elif not future.exception():
            self.w.status.value = "No quick fix here"

    def apply_fix(self, path: str, action) -> None:
        self.w._changes.make(action.title, action.edits, functools.partial(self.run_fix_command, path, action))

    def run_fix_command(self, path: str, action) -> None:
        if action.command is None:
            return
        if action.command.name in RENAME_COMMANDS:
            self.w._renaming.show_rename()
            return
        asked_on = {name: document.text for name, document in self.w._documents.items()}
        self.w.core.code_model.run_command_async(path, action.command).add_done_callback(
            lambda future: self.w._post(lambda: self.command_ran(action.title, asked_on, future))
        )

    def command_ran(self, title: str, asked_on: dict[str, str], future) -> None:
        try:
            edits = future.result()
        except CommandError as error:
            self.w.status.value = f"{title}: {error}"
            return
        now = {edit.path: self.w._documents[edit.path].text for edit in edits if edit.path in self.w._documents}
        if any(asked_on.get(path) != text for path, text in now.items()):
            self.w.status.value = f"{title}: the file changed meanwhile, try again"
            return
        self.w._changes.make(title, edits)

    def apply_everywhere(self, edits) -> list[str]:
        """The files left as they were: a link's, or one that cannot be written."""
        inside = by_file([edit for edit in edits if not is_outside(edit.path)])
        return [path for path, group in inside.items() if not self.could_apply(path, group)]

    def could_apply(self, path: str, edits: list) -> bool:
        try:
            self.apply_edits(path, edits)
        except (OSError, ValueError):
            _LOGGER.exception("%s was not edited", path)
            return False
        return True

    def format_document(self, selection: bool = False) -> None:
        path = self.w._path
        if path is None or self.w.core.documents.get(path) is None:
            self.w.status.value = "Open a file to format"
            return
        asked_on = self.w._documents[path].text
        lines = selected_lines(self.w._documents[path].selection) if selection else None
        if is_markdown(path):
            self.align_tables(path, lines)
            return
        self.formatting(path, lines).add_done_callback(
            lambda future: self.w._post(lambda: self.formatted(path, asked_on, future))
        )

    def align_tables(self, path: str, lines: tuple[int, int] | None) -> None:
        text = self.w._documents[path].text
        rows = text.split("\n")
        first, last = lines or (1, len(rows))
        aligned = markdown_tables.aligned("\n".join(rows[first - 1 : last]))
        new = "\n".join([*rows[: first - 1], aligned, *rows[last:]])
        if new != text:
            self.replace_text(path, new)
        self.w.status.value = "Its tables are aligned" if new != text else "Nothing to align in it"

    def formatted(self, path: str, asked_on: str, future) -> None:
        try:
            edits = future.result()
        except Exception as error:
            _LOGGER.exception("formatting failed")
            self.w.status.value = f"Format failed: {error}"
            return
        if not edits:
            self.w.status.value = (
                "Nothing to format, or this language's server does not format"
            )
            return
        if path not in self.w._documents or self.w._documents[path].text != asked_on:
            self.w.status.value = (
                "The file changed while it was formatted: format it again"
            )
            return
        self.apply_edits(path, edits)
        self.w.status.value = "Formatted"

    def apply_edits(self, path: str, edits: list) -> None:
        """An open file is edited in place (one undo step); a closed one is rewritten on disk."""
        source = self.w._documents.get(path)
        if source is None:  # also a file only the symbol graph reads now
            file = self.w.core.workspace.root / path
            if not is_ours(self.w.core.workspace.root, path):
                raise OSError(f"{path} is a link, or not the project's")
            save_text(file, apply_edits(file.read_text(encoding="utf-8"), edits))
            self.w._kept.saved(path)
            return
        uniform = uniform_ranges(source.text, edits)
        if uniform is None:  # the span the edits changed, replaced as one undo step
            self.replace_text(path, apply_edits(source.text, edits))
        else:
            new_text, ranges = uniform
            with undone_apart(source):
                source.replace_each(ranges, new_text)

    def replace_text(self, path: str, text: str) -> None:
        """An open file's whole text, in one undo step."""
        source = self.w._documents[path]
        span = changed_span(source.text, text)
        if span is not None:
            with undone_apart(source):
                source.replace(*span)
