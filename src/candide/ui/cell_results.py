"""What a cell gave when it ran, one block under another: pages, logs, and the row for what its code asks the user. Of a notebook's
cells and of a script's pieces."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field

import prism

from candide.core.ansi import strip_ansi
from candide.core.notebook_session import Question
from candide.ui import notebook_page
from candide.ui.console_log import styled_lines
from candide.ui.page_links import open_web

ANSWERS = ("ask", "ask_hidden")  # among the results: the row for a line of the user's, and for a password
_IN_CELL = re.compile(r"(?:Cell |Input )?In ?\[(\d+)\], (?:line (\d+)|in <cell line: (\d+)>)")
_TO_CELL = re.compile(r"In\[(\d+)\]:(\d+)")


def _cell_links(text: str) -> list[tuple[int, int, str]]:
    """Of what Python says of an error: "Cell In[3], line 2"."""
    return [(*found.span(), f"In[{found[1]}]:{int(found[2] or found[3]) - 1}") for found in _IN_CELL.finditer(text)]


def cell_of(target: str) -> tuple[int, int] | None:
    """The number of the cell and the line, from 0, that a link leads to."""
    found = _TO_CELL.fullmatch(target)
    return (int(found[1]), int(found[2])) if found else None


@dataclass
class Calls:
    """What the results call."""

    show_page: Callable[[Block, notebook_page.Page], None]
    open_place: Callable[[str, str], None]  # that a log names, a file's or `cell_of`'s; and the text it was clicked in
    answer: Callable[[str], None]
    bases: Callable[[], list[pathlib.Path]]  # where the files that a log names are looked for
    made: Callable[[object], None] = lambda _doc: None  # a document that was made


@dataclass
class Block:
    """Results, or a text as it reads: a page, or a log with a terminal's colours."""

    doc: object
    content: str | None = None
    pictures: dict[str, object] = field(default_factory=dict)  # those the document has

    def show_log(self, text: str, bases: list[pathlib.Path], root: pathlib.Path) -> None:
        self.content = text
        self.doc.clear()
        self.doc.append(styled_lines(text.split("\n"), bases, root, _cell_links))


class CellResults:
    def __init__(self, window, name: str, calls: Calls):
        self._window, self._name, self._calls = window, name, calls
        self.names = self._make("blocks", prism.list_field([]))
        self.blocks: dict[str, Block] = {}
        self.question: Question | None = None
        self._outputs: object = None
        self._asked: Question | None = None  # the last one that had the row
        self._answer_rows: dict[str, tuple] = {}

    def _make(self, what: str, made):
        return self._window.new_field(made, f"{self._name}_{what}")

    @property
    def shown_names(self) -> list[str]:
        return self.names.to_list()

    def docs(self) -> list:
        """Those in sight, from the top."""
        return [self.blocks[name].doc for name in self.shown_names if name not in ANSWERS]

    def build(self, vb) -> None:
        vb.each(self.names, self._build_block)

    def _build_block(self, vb, name: str) -> None:
        if name in ANSWERS:
            prompt, answer = self._answer_row(name)
            vb.hstack(lambda: (vb.widget(prompt), vb.widget(answer)))
            return
        doc = self._block(name).doc
        if name.startswith("log"):
            vb.log_view(doc, grows=True)
        else:
            vb.text_editor(doc, read_only=True, grows=True)

    # What it shows

    def forget(self) -> None:
        """Another cell's results come next, whatever they are."""
        self._outputs = None

    def show_text(self, page: notebook_page.Page | None) -> None:
        """A text cell as it reads; None while it is edited."""
        self._outputs, self.question = None, None
        self._show([] if page is None else [("page0", page)])

    def show(self, outputs: list[dict], question: Question | None) -> None:
        if outputs is self._outputs and question is self.question:
            return
        self._outputs, self.question = outputs, question
        self._show([(f"{kind}{at}", page) for at, (kind, page) in enumerate(notebook_page.results_of(outputs))])

    def _show(self, wanted: list[tuple[str, notebook_page.Page]]) -> None:
        for name, page in wanted:
            block = self._block(name)
            if page.text == block.content:
                continue
            if name.startswith("log"):
                block.show_log(page.text, self._calls.bases(), self._window.core.workspace.root)
            else:
                block.content = page.text
                self._calls.show_page(block, page)
        if (names := [name for name, _page in wanted] + self._ask()) != self.shown_names:
            self.names.replace_all(names)

    def _block(self, name: str) -> Block:
        if name not in self.blocks:
            doc = self._window.new_document("")
            # Others may have written a page: its links open on the web alone.
            doc.set_link_click((lambda target: self._calls.open_place(target, doc.text)) if name.startswith("log") else open_web)
            self._calls.made(doc)
            self.blocks[name] = Block(doc)
        return self.blocks[name]

    # What the code asks the user for

    def _ask(self) -> list[str]:
        """The row for the answer, none without a question."""
        question = self.question
        if question is None:
            return []
        name = ANSWERS[question.hidden]
        prompt, answer = self._answer_row(name)
        prompt.value = " ".join(strip_ansi(question.prompt).split()) or "The code asks for a line:"
        if question is not self._asked:
            self._asked, answer.value = question, ""
        return [name]

    def _answer_row(self, name: str) -> tuple:
        if name not in self._answer_rows:
            answer = self._make(f"{name}_field", prism.text_field("", placeholder="Your answer, then Enter", password=name == ANSWERS[True]))
            answer.on_submit(lambda *_: self._calls.answer(answer.value))
            self._answer_rows[name] = self._make(f"{name}_prompt", prism.label("")), answer
        return self._answer_rows[name]

    def focus_answer(self) -> None:
        if self._asked is not None:
            self._answer_row(ANSWERS[self._asked.hidden])[1].focus()
