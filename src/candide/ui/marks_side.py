"""What is known of the code, shown in its files: problems and coverage in the margin, the Problems panel, F4.
Held by the window, `w`. Its thread only."""

from __future__ import annotations

import itertools

from candide.core.location import utf16_to_byte
from candide.plugins import coverage_model
from candide.plugins.compiler_column import column_said
from candide.ui import hints
from candide.ui.clipboard import copy_text
from candide.ui.context_menus import output_items
from candide.ui.editor_lsp import line_of, marks_of
from candide.ui.problems import cell_of, count_text
from candide.ui.tests_panel import ASK

_FACTS_AT_ONCE = 200  # files whose new problems and coverage are shown in one go


class MarksSide:
    def __init__(self, window):
        self.w = window

    def problems_menu_choice(self, label: str) -> None:
        if self.w._tidy_fixes.chosen(label):
            return
        if label == "Copy":
            node = self.w.problems.selected
            copy_text(self.w.problems_source.text_of(node) if node is not None else "")
        elif label == "Copy all":
            copy_text(self.w.problems_source.text())
        elif label == ASK and self.w.problems.selected is not None:
            self.w._failures.ask_about_problems(self.w.problems_source.text_of(self.w.problems.selected))

    def problems_menu_items(self) -> list[str]:
        """On a file's row, "Ask an agent" is about all its problems; the fixes of the problem that is chosen come first."""
        items, chosen = output_items(copy_selection=True, clear=False), self.w.problems.selected
        fixes = self.w._tidy_fixes.offered(self.w.problems_source.fact_of(chosen) if chosen is not None else None)
        rest = [*items, "-", ASK] if self.w._failures.can_ask and chosen is not None else items
        return [*fixes, "-", *rest] if fixes else rest

    def open_noted_place(self, path: str, line: int) -> None:
        if not self.w._refuse_other_computer(path):
            self.w._go_to_line(path, line)

    def column_of_message(self, path: str, line: int, column: int, code: str, said: str) -> int:
        """The editor's column for one that a compiler gives, in its own count, of the line `code`."""
        found = (
            fact.location.range.start.character
            for fact in self.w.core.facts.of(path, "diagnostic")
            if fact.location.range.start.line == line and fact.data.get("column") == column
        )
        known = next(found, None)
        return known if known is not None else column_said(said, path, line, column, code)

    def build_problems(self, vb):
        vb.vstack(
            lambda: (
                vb.tree(self.w.problems, detail=False, filter=True),
                vb.when_empty(hints.PROBLEMS),
                vb.context_menu(self.w.problems_menu),
            )
        )

    def facts_changed(self, path: str) -> None:
        with self.w._facts_lock:
            first = not self.w._facts_waiting
            self.w._facts_waiting[path] = None
        if first:
            self.w._post(self.apply_facts_changes)

    def apply_facts_changes(self) -> None:
        """A part of the files at a time: the window answers between two."""
        with self.w._facts_lock:
            paths = list(itertools.islice(self.w._facts_waiting, _FACTS_AT_ONCE))
            for path in paths:
                del self.w._facts_waiting[path]
            more = bool(self.w._facts_waiting)
        try:
            self.show_facts(paths)
        finally:
            if more:
                self.w._post(self.apply_facts_changes)

    def show_facts(self, paths: list[str]) -> None:
        for path in paths:
            self.refresh_marks(path)
        found = self.w.core.facts.of_files(paths, "diagnostic")
        before = self.w.problems_source.errors(paths)
        self.w.problems_source.set_files(found)
        self.w._news.problems_changed(before, self.w.problems_source.errors(paths), self.w._path)
        self.show_problems()
        self.w._unbuilt.look()
        ran = self.w.core.facts.of_files(paths, coverage_model.KIND)
        if any([self.w.tree_source.set_coverage(path, coverage_model.counts(facts)) for path, facts in ran.items()]):
            self.w.files.refresh()

    def refresh_marks(self, path: str) -> None:
        document = self.w._documents.get(path)
        if document is not None:
            self.show_marks(path)
            self.w._look_again(path)
            self.w._outline.problems_told(path)
            self.show_coverage(path, document)

    def show_marks(self, path: str) -> None:
        """Under an open file's words: what is misspelt, then its problems, that show where both are."""
        document = self.w._documents[path]
        text = document.text
        document.set_marks([*self.w._spelling.marks(path, text), *marks_of(text, self.w.core.facts.of(path, "diagnostic"))])

    def show_coverage(self, path: str, document) -> None:
        """Another text than the one the tests ran keeps what its edits left of the colours."""
        lines = coverage_model.lines_in(self.w.core.facts.of(path, coverage_model.KIND), document.text)
        if lines is not None:
            document.set_line_coverage(*lines)

    def refresh_problems(self) -> None:
        """The open file changed: its problems come first."""
        self.w.problems_source.set_current(self.w._path)
        self.show_problems()

    def show_problems(self) -> None:
        new = [node for node in self.w.problems_source.files() if node not in self.w._problem_files]
        self.w._problem_files.update(new)  # unfolded, once
        self.w.problems.expand_all(new)  # reads the rows again, new ones or not
        self.w.problem_count.value = count_text(self.w.problems_source.all())

    def problem_place(self) -> tuple[str, int, int, int]:
        here = self.w._caret_location()
        if here is None:
            return self.w._notebooks.place() or ("", 0, -1, 0)
        return here.path, 0, here.range.start.line, here.range.start.character

    def step_problem(self, forward: bool) -> None:
        fact = self.w.problems_source.step(self.problem_place(), forward)
        if fact is None:
            self.w.status.value = "No problem to go to"
            return
        self.open_problem(fact)
        self.w.status.value = fact.message.partition("\n")[0]

    def open_problem(self, fact) -> None:
        path, start = fact.location.path, fact.location.range.start
        if self.w._refuse_other_computer(path):
            return
        self.w._open(path)
        if (cell := cell_of(fact)) is not None:
            self.w._notebooks.go_to_cell(path, cell - 1, start.line, start.character)
            return
        document = self.w._documents.get(path)
        if document is not None:
            document.jump_to(start.line, utf16_to_byte(line_of(document.text, start.line), start.character))
