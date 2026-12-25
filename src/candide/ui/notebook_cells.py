"""The cells of a notebook as the window shows them, each with its own editor and its results below. What a cell is and
what is done with it belongs to `notebook_window.py`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import prism

from candide.core import notebook as nb
from candide.core.ansi import strip_ansi
from candide.core.conflicts import BOTH, FIRST, SECOND, Conflict, find, take
from candide.core.code_model import TextEdit
from candide.core.facts import Fact
from candide.core.notebook_session import Question
from candide.core.wrapping import wraps
from candide.ui import notebook_page
from candide.ui.editor_keys import undone_apart
from candide.ui.editor_lsp import byte_position, marks_of

_EMPTY_TEXT = "*An empty text*"
ASK_HERE = "Ask an agent…"  # above a conflict
_ANSWERS = ("ask", "ask_hidden")  # among a cell's results: the row for a line of the user's, and for a password


@dataclass
class Look:
    """What a cell looks like besides its own content."""

    language: str
    markdown: str  # the name of its colours in an editor
    state: str = ""  # "running" or "waiting"
    chosen: bool = False
    question: Question | None = None  # what its code asks for
    note: str = ""  # what git left to look at beside its text
    may_ask: bool = False  # an agent, about a conflict in it


@dataclass
class Acts:
    """What a cell calls when the user does something in it. A key's answer: whether it was taken."""

    chosen: Callable[[CellView], None]
    typed: Callable[[CellView], None]
    moved: Callable[[CellView], None]  # the caret in its code
    pressed: Callable[[CellView, object, str], bool]  # in this document of the cell
    edit: Callable[[CellView], None]
    pressed_in: Callable[[CellView, int], None]  # with the mouse, anywhere in it; 2: a double click
    build_tools: Callable[[CellView, object, str], None]  # those of the chosen cell, for what it is now
    show_page: Callable[[Block, notebook_page.Page, CellView], None]
    open_link: Callable[[str], None]
    complete: Callable[[CellView, int, int], list]
    hover: Callable[[CellView, int, int], str | None]
    answer: Callable[[CellView, str], None]
    ask_agent: Callable[[CellView, Conflict], None]


@dataclass
class Block:
    """Results, or a text as it reads: a page, or a log with a terminal's colours."""

    doc: object
    content: str | None = None
    pictures: dict[str, object] = field(default_factory=dict)  # those the document has

    def show(self, page: notebook_page.Page, log: bool, show_page: Callable[[Block, notebook_page.Page], None]) -> None:
        if page.text == self.content:
            return
        self.content = page.text
        if log:
            decoder = prism.AnsiDecoder()
            self.doc.clear()
            self.doc.append([decoder.line(line) for line in page.text.split("\n")])
        else:
            show_page(self, page)


class CellView:
    """Made once and used again for another cell when its own is gone: a window keeps the documents it made."""

    def __init__(self, window, name: str, acts: Acts):
        make = lambda what, made: window.new_field(made, f"notebook_{name}_{what}")
        self.name, self._window, self._acts = name, window, acts
        self.cell: dict = {}
        self.margin = make("margin", prism.field(""))
        self.chosen = make("chosen", prism.field(False))
        self.said = make("said", prism.label(""))  # what is to know of it besides
        self.said_there = make("said_there", prism.field(False))
        self.tools = make("tools", prism.list_field([]))  # one name while it is the chosen cell: what it is now
        self.editing = make("editing", prism.field(True))
        self.names = make("blocks", prism.list_field([]))
        self.code = window.new_document("")
        self.blocks: dict[str, Block] = {}
        self._source: str | None = None
        self._language: str | None = None
        self._outputs: object = None
        self._question: Question | None = None
        self._asked: Question | None = None  # the last one that had the row
        self._answer_rows: dict[str, tuple] = {}
        self._loading = False
        self._looked_at = "", False  # the text whose conflicts are shown, and whether an agent can be asked
        self.problems: list[Fact] = []
        self._listen(self.code)
        self.code.observe_caret(lambda _at: acts.moved(self))
        self.code.set_phantom_click(self._take_side)
        self.code.set_completer(lambda line, byte: acts.complete(self, line, byte))
        self.code.set_hover(lambda line, byte: acts.hover(self, line, byte), markdown=True)
        self.code.observe(lambda *_: None if self._loading else acts.typed(self))

    @property
    def is_text(self) -> bool:
        return self.cell["cell_type"] == "markdown"

    @property
    def shown_names(self) -> list[str]:
        return self.names.to_list()

    def docs(self) -> list:
        """Those in sight, from the top."""
        return [self.code] * self.editing.value + [self.blocks[name].doc for name in self.shown_names if name not in _ANSWERS]

    def build(self, vb) -> None:
        vb.with_corner(
            lambda: vb.part(lambda: self._build_content(vb), chosen=self.chosen, note=self.margin, on_press=lambda clicks: self._acts.pressed_in(self, clicks)),
            lambda: vb.each(self.tools, lambda part, state: self._acts.build_tools(self, part, state)),
        )

    def _build_content(self, vb) -> None:
        vb.visible_if(self.said_there, lambda: vb.widget(self.said))
        vb.visible_if(self.editing, lambda: vb.code_editor(self.code, minimap=False, grows=True, tinted=True))
        vb.each(self.names, self._build_block)

    def _build_block(self, vb, name: str) -> None:
        if name in _ANSWERS:
            prompt, answer = self._answer_row(name)
            vb.hstack(lambda: (vb.widget(prompt), vb.widget(answer)))
            return
        doc = self._block(name).doc
        if name.startswith("log"):
            vb.log_view(doc, grows=True)
        else:
            vb.text_editor(doc, read_only=True, grows=True)

    def edit_code(self, edits: list[TextEdit]) -> None:
        """One step to take back, whatever their number."""
        text = self.code.text
        with undone_apart(self.code):
            for edit in sorted(edits, key=lambda each: (each.range.start.line, each.range.start.character), reverse=True):
                self.code.replace(byte_position(text, edit.range.start), byte_position(text, edit.range.end), edit.new_text)

    # What it shows

    def take(self, cell: dict, look: Look, editing: bool) -> None:
        """Another cell than the one it had."""
        self.cell, self._source, self._outputs = cell, None, None
        self.show_problems([])
        self.code.set_close_pairs(self._window.core.settings.current.close_pairs)
        self.editing.value = editing or not self.is_text
        self.show(look)

    def show(self, look: Look) -> None:
        cell = self.cell
        self.margin.value = notebook_page.margin(cell, look.state)
        self.chosen.value = look.chosen
        self.said.value, self.said_there.value = look.note, bool(look.note)
        state = ("editing" if self.editing.value else "reading") if self.is_text else "running" if look.state else cell["cell_type"]
        if (tools := [state] * look.chosen) != self.tools.to_list():
            self.tools.replace_all(tools)
        self._show_source(look)
        self._show_conflicts(look.may_ask)
        self._show_blocks(look.question)

    def show_problems(self, problems: list[Fact]) -> None:
        self.problems = problems
        self.code.set_marks(marks_of(self.code.text, problems))

    def _show_source(self, look: Look) -> None:
        kind = self.cell["cell_type"]
        language = look.language if kind == "code" else look.markdown if kind == "markdown" else ""
        if language != self._language:
            self._language = language
            self.code.set_language(language)
            self.code.set_semantic_spans([])
            self.code.set_inlay_hints([])
            self.code.set_wrap(wraps("cell.md" if self.is_text else "cell.py", self._window.core.settings.current.wrap))
        if (source := nb.source_of(self.cell)) != self._source:
            self._source = source
            if source != self.code.text:
                self._load(source)

    def _show_conflicts(self, may_ask: bool) -> None:
        """What git left in the cell: what to do is written above each."""
        text = self.code.text
        if (text, may_ask) == self._looked_at:
            return
        self._looked_at = text, may_ask
        self.code.set_phantom_lines([words for at, each in enumerate(find(text)) for words in _words_above(at, each, may_ask)])

    def _take_side(self, tag: int, word: str) -> None:
        conflicts = find(self.code.text)
        if tag < len(conflicts) and word == ASK_HERE:
            self._acts.ask_agent(self, conflicts[tag])
        elif tag < len(conflicts) and (which := _sides_of(conflicts[tag]).get(word)) is not None:
            with undone_apart(self.code):
                self.code.replace(*take(self.code.text, conflicts[tag], which))

    def _load(self, source: str) -> None:
        self._loading = True
        try:
            self.code.set_text(source)
        finally:
            self._loading = False

    def _show_blocks(self, question: Question | None) -> None:
        if self.is_text:
            wanted = [] if self.editing.value else [("page0", notebook_page.text_page(self.cell, _EMPTY_TEXT))]
        elif (outputs := nb.outputs_of(self.cell)) is self._outputs and question is self._question:
            return
        else:
            self._outputs, self._question = outputs, question
            wanted = [(f"{kind}{at}", page) for at, (kind, page) in enumerate(notebook_page.results_of(outputs))]
        for name, page in wanted:
            self._block(name).show(page, name.startswith("log"), lambda block, page: self._acts.show_page(block, page, self))
        if (names := [name for name, _page in wanted] + self._ask(question)) != self.shown_names:
            self.names.replace_all(names)

    # What its code asks the user for

    def _ask(self, question: Question | None) -> list[str]:
        """The row for the answer, none without a question."""
        if question is None or self.is_text:
            return []
        name = _ANSWERS[question.hidden]
        prompt, answer = self._answer_row(name)
        prompt.value = " ".join(strip_ansi(question.prompt).split()) or "The code asks for a line:"
        if question is not self._asked:
            self._asked, answer.value = question, ""
        return [name]

    def _answer_row(self, name: str) -> tuple:
        if name not in self._answer_rows:
            make = lambda what, made: self._window.new_field(made, f"notebook_{self.name}_{name}_{what}")
            answer = make("field", prism.text_field("", placeholder="Your answer, then Enter", password=name == _ANSWERS[True]))
            answer.on_submit(lambda *_: self._acts.answer(self, answer.value))
            self._answer_rows[name] = make("prompt", prism.label("")), answer
        return self._answer_rows[name]

    def focus_answer(self) -> None:
        if self._asked is not None:
            self._answer_row(_ANSWERS[self._asked.hidden])[1].focus()

    def _block(self, name: str) -> Block:
        if name not in self.blocks:
            doc = self._window.new_document("")
            doc.set_link_click(self._acts.open_link)
            self._listen(doc)
            self.blocks[name] = Block(doc)
        return self.blocks[name]

    def _listen(self, doc) -> None:
        doc.observe_focus(lambda: self._acts.chosen(self))
        doc.set_key_handler(lambda kind, value: kind == "key" and self._acts.pressed(self, doc, value))

    # The keyboard

    def edit(self, look: Look) -> None:
        """A text shows as it is written; its editor has the keyboard."""
        self.editing.value = True
        self.show(look)
        self.code.focus()

    def read(self, look: Look) -> None:
        """A text shows as it reads."""
        if self.is_text and self.editing.value:
            self.editing.value = False
            self.show(look)

    def enter(self, from_below: bool = False) -> None:
        """The keyboard comes to it, at its end when it comes from below."""
        docs = self.docs()
        if docs:
            doc = docs[-1 if from_below and not self.editing.value else 0]
            doc.set_caret(doc.text.count("\n") if from_below else 0, 0)
            doc.focus()

    def take_keyboard(self) -> None:
        """Where the caret is, unless its code asks the user for something."""
        if self._question is not None:
            self.focus_answer()
        elif docs := self.docs():
            docs[0].focus()

    def leaves(self, doc, key: str) -> bool:
        """Whether this arrow key goes out of the document: up on its first line, down on its last."""
        return doc.caret[0] == (0 if key == "Up" else doc.text.count("\n"))


def _sides_of(conflict: Conflict) -> dict[str, str]:
    """What may be clicked above it."""
    first, second = conflict.first_label or "the first", conflict.second_label or "the second"
    return {f"Take {first}": FIRST, f"Take {second}": SECOND, "Take both": BOTH} if conflict.sure else {}


def _words_above(tag: int, conflict: Conflict, may_ask: bool) -> list[tuple[int, str, list[str], int]]:
    return [(conflict.begin, "header", words, tag)] if (words := [*_sides_of(conflict), *([ASK_HERE] if may_ask else [])]) else []
