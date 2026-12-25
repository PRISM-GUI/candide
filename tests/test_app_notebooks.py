"""Notebooks in a headless window, with a kernel that needs no Jupyter."""

import concurrent.futures
import json
import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.code_model import Signature
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.ui import notebook_window

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
FAKE = pathlib.Path(__file__).parent / "core" / "fake_kernel.py"
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


@pytest.fixture(autouse=True)
def fake_kernel(monkeypatch):
    monkeypatch.setattr(notebook_window, "kernel_command", lambda root: [sys.executable, str(FAKE)])


def _write(tmp_path, *cells, name="a.ipynb"):
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, kind, source) for kind, source in cells]
    (tmp_path / name).write_bytes(nb.write(book))
    return tmp_path / name


class Shown:
    """The window and its notebook."""

    def __init__(self, tmp_path, *cells, trusted=True):
        self.file = _write(tmp_path, *cells)
        if trusted:
            Trust().trust(tmp_path)
        self.window = build_window(open_workspace(tmp_path), self.file)

    def __enter__(self):
        self._running = prism.headless(self.window, timeout=20)
        self.app = self._running.__enter__()
        self.app.wait_until(lambda: self.tab is not None and self.tab.book is not None and len(self.tab.names.to_list()) == len(self.cells), 10)
        return self

    def __exit__(self, *error):
        try:
            self._running.__exit__(*error)
        finally:
            self.window.close()

    @property
    def tab(self):
        return self.window._notebooks._tabs.get("a.ipynb")

    @property
    def cells(self):
        return self.tab.book.cells

    def docs(self, at=None):
        views = [view for cell in self.cells if (view := self.tab.views.get(id(cell)))]  # one may be on its way
        return [doc for view in (views if at is None else [views[at]]) for doc in view.docs()]

    @property
    def page(self):
        """What the cells show, their headers left out."""
        return "\n".join(doc.text for doc in self.docs())

    def heads(self):
        return [self.tab.views[id(cell)].head.value for cell in self.cells if id(cell) in self.tab.views]

    def press(self, key, at=0):
        """In the first document of a cell, as its editor hands it on. Whether the notebook took it."""
        taken = []
        view = self.tab.in_order()[at]
        self.window._post(lambda: taken.append(self.window._notebooks._pressed(view, view.docs()[0], key)))
        self.until(lambda: taken)
        return taken[0]

    def act(self, label):
        self.window._post(lambda: self.window._notebooks.act(label))

    def type(self, text):
        self.tab.view.code.set_text(text)

    def until(self, reached, seconds=15):
        self.app.wait_until(reached, seconds)

    def finished(self):
        self.until(lambda: self.tab.session is not None and not self.tab.session.busy and self.tab.gave and not self.tab.drawing)

    def saved(self):
        return json.loads(self.file.read_bytes())


CELLS = [("markdown", "# Title\n\nwords"), ("code", "x = 20\nprint('hello')"), ("code", "x + 1")]


def test_a_notebook_opens_as_a_page_and_nothing_runs(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert shown.page.split("\n") == ["Title", "words", "x = 20", "print('hello')", "x + 1"]
        assert shown.heads() == ["▸ Text", "In [ ]", "In [ ]"] and not shown.tab.session.alive
        assert shown.window.notebook_menu_there.value and shown.window.current_path is None
        assert shown.window.status.value == "a.ipynb"


def test_run_and_go_down_through_a_notebook_then_save_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        for _ in CELLS:
            shown.act("Run Cell and Go Down")
        shown.until(lambda: len(shown.cells) == 4)
        shown.finished()
        shown.until(lambda: "hello" in shown.page.split("\n") and "21" in shown.page and "In [2]" in shown.heads())
        assert shown.tab.chosen is shown.cells[3] and shown.window.unsaved_files() == ["a.ipynb"]
        shown.window._post(shown.window._save)
        shown.until(lambda: len(shown.saved()["cells"]) == 4)
        assert shown.saved()["cells"][2]["outputs"][0]["data"] == {"text/plain": ["21"]}
        shown.until(lambda: not shown.window.unsaved_files() and "idle" in shown.tab.state.value)


def test_typing_changes_the_cell_the_page_and_nothing_else(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        before = shown.file.read_text().splitlines()
        shown.docs(2)[0].set_text("x + 2")
        shown.until(lambda: nb.source_of(shown.cells[2]) == "x + 2" and shown.window.unsaved_files())
        shown.window._post(shown.window._save)
        shown.until(lambda: shown.saved()["cells"][2]["source"] == ["x + 2"])
        after = shown.file.read_text().splitlines()
        assert [line.strip() for line in after if line not in before] == ['"x + 2"']


def test_the_keyboard_in_a_cell_chooses_it_its_text_changed_for_it_does_not(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        shown.docs(2)[0].set_caret(0, 2)
        shown.docs(1)[0].focus()
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.until(lambda: shown.tab.about.value == "Cell 2 of 3, code" and shown.heads() == ["Text", "▸ In [ ]", "In [ ]"])


def test_a_text_is_edited_as_written_and_read_again_when_run(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert shown.press("Enter")
        shown.until(lambda: shown.docs(0)[0].text == "# Title\n\nwords")
        shown.type("# Other")
        shown.until(lambda: shown.window.unsaved_files())
        assert not shown.press("Enter")
        assert shown.press("Shift+Enter")
        shown.until(lambda: shown.docs(0)[0].text == "Other" and shown.tab.chosen is shown.cells[1])
        assert not shown.tab.session.alive


def test_arrows_go_from_cell_to_cell_at_their_ends(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert not shown.press("Up", 0) and not shown.press("Down", 1)
        assert shown.press("Up", 1)
        shown.until(lambda: shown.tab.chosen is shown.cells[0])
        assert shown.press("Down", 2) is False
        shown.docs(1)[0].set_caret(1, 0)
        shown.until(lambda: shown.docs(1)[0].caret[0] == 1)
        assert shown.press("Down", 1)
        shown.until(lambda: shown.tab.chosen is shown.cells[2])


def test_find_goes_through_all_the_cells_and_round(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert shown.press("Ctrl+F") and shown.tab.find_there.value
        shown.tab.find.value = "X"
        for cell, said in ((1, "1 of 2"), (2, "2 of 2"), (1, "1 of 2")):
            assert shown.press("F3", at=shown.tab.book.index(shown.tab.chosen))
            shown.until(lambda said=said: shown.tab.found.value == said)
            assert shown.tab.chosen is shown.cells[cell]
        shown.until(lambda: shown.docs(1)[0].selection == ((0, 0), (0, 1)))
        shown.tab.find.value = "nowhere"
        assert shown.press("F3")
        shown.until(lambda: shown.tab.found.value == "Not found")
        assert shown.press("Esc") and not shown.tab.find_there.value


def test_a_cell_is_completed_with_what_the_cells_above_name(tmp_path, monkeypatch):
    with Shown(tmp_path, *CELLS) as shown:
        asked, side = [], shown.window._notebooks
        answers = lambda path, _document, line, byte: asked.append((path, line, byte)) or [("print", "print", "")]
        monkeypatch.setattr(shown.window._lsp, "completions", answers)
        monkeypatch.setattr(shown.window._lsp, "hover", lambda *where: None if answers(*where) is None else "what it is")
        text, _first, last = shown.tab.in_order()
        found = []
        shown.window._post(lambda: found.extend([side._complete(last, 0, 1), side._hover(last, 0, 0), side._complete(text, 0, 1)]))
        shown.until(lambda: len(found) == 3)
        assert found == [[("print", "print", "")], "what it is", []]
        assert asked == [("a.ipynb.cells.py", 2, 1), ("a.ipynb.cells.py", 2, 0)]
        documents = shown.window.core.documents
        assert documents.get("a.ipynb.cells.py").text == "x = 20\nprint('hello')\nx + 1\n"
        last.code.set_text("x + 2")
        shown.until(lambda: nb.source_of(shown.cells[2]) == "x + 2")
        shown.window._post(lambda: side._complete(last, 0, 1))
        shown.until(lambda: documents.get("a.ipynb.cells.py").text.endswith("x + 2\n"))


def test_what_a_call_takes_and_the_uses_of_a_name_show_in_the_cells(tmp_path, monkeypatch):
    with Shown(tmp_path, *CELLS) as shown:
        code = shown.window.core.code_model

        def answer(value):
            future = concurrent.futures.Future()
            future.set_result(value)
            return future

        at = lambda line: Range(Position(line, 0), Position(line, 1))
        monkeypatch.setattr(code, "uses_async", lambda where: answer([at(0), at(2)] if where.range.start.line == 2 else []))
        monkeypatch.setattr(code, "signature_async", lambda where: answer(Signature("print(what)", (6, 10), "")))
        _text, first, last = shown.tab.in_order()
        last.code.focus()
        last.code.set_caret(0, 1)
        shown.until(lambda: first.code.uses == [(0, 0, 1)] and last.code.uses == [(0, 0, 1)])
        first.code.focus()
        first.code.set_caret(1, 6)
        shown.until(lambda: shown.tab.chosen is shown.cells[1] and first.code.caret == (1, 6))
        shown.window._post(shown.window._say_call)
        shown.until(lambda: first.code.call_hint is not None)
        assert first.code.call_hint == "print(what)"
        last.code.focus()
        shown.until(lambda: first.code.call_hint is None)


def test_a_problem_of_the_code_is_said_in_its_cell(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        facts, name = shown.window.core.facts, "a.ipynb.cells.py"
        shown.until(lambda: shown.window.core.documents.get(name) is not None)  # told without being asked
        at = Range(Position(1, 0), Position(1, 5))
        facts.replace("pyright", name, [Fact("cell_diagnostic", Location(name, at), "pyright", 0, "no such name", data={"severity": "error"})])
        _text, first, last = shown.tab.in_order()
        shown.until(lambda: first.problems)
        said = []
        shown.window._post(lambda: said.append((shown.window._notebooks._hover(first, 1, 2), last.problems)))
        shown.until(lambda: said)
        assert "no such name" in said[0][0] and said[0][1] == []
        problems = shown.window.problems_source
        shown.until(lambda: problems.text() == "a.ipynb, cell 2, 2:1: error: no such name")
        shown.window._post(lambda: shown.window._open_problem(problems.all()[0]))
        shown.until(lambda: shown.tab.chosen is shown.cells[1] and first.code.caret == (1, 0))
        facts.replace("pyright", name, [])
        shown.until(lambda: not first.problems and not problems.all())


def test_a_line_of_the_file_opens_at_its_cell(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        line = next(at for at, words in enumerate(shown.file.read_text().splitlines()) if "print" in words)
        shown.window._post(lambda: shown.window._go_to_line("a.ipynb", line))
        shown.until(lambda: shown.tab.chosen is shown.cells[1] and shown.docs(1)[0].caret[0] == 1)


def test_its_keys_do_nothing_with_the_keyboard_in_a_panel(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        asked = []
        shown.window._notebooks._actions["Run Cell"] = asked.append
        shown.window._post(lambda: (shown.window._reveal_panel("search"), shown.window.se_query.focus()))
        shown.until(lambda: shown.window.layout.auto_open == "search")
        shown.app.press_keys(["Ctrl+Enter"])
        shown.app.type_text("typed")
        shown.until(lambda: shown.window.se_query.value == "typed")
        assert asked == []


def test_f12_goes_to_the_cell_or_the_file_that_defines_a_name(tmp_path, monkeypatch):
    with Shown(tmp_path, *CELLS) as shown:
        code, asked = shown.window.core.code_model, []
        answer = concurrent.futures.Future()
        answer.set_result([Location("a.ipynb.cells.py", Range(Position(1, 0), Position(1, 1)))])
        monkeypatch.setattr(code, "definition_async", lambda at: asked.append(at) or answer)
        assert shown.press("F12", 2)
        shown.until(lambda: shown.tab.chosen is shown.cells[1] and shown.docs(1)[0].caret[0] == 1)
        assert asked[0].path == "a.ipynb.cells.py" and asked[0].range.start.line == 2


def test_a_cell_keeps_its_editor_and_what_can_be_undone_when_others_come(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        kept = shown.tab.in_order()[2]
        shown.act("Insert Cell Above")
        shown.until(lambda: len(shown.tab.names.to_list()) == 4)
        assert shown.tab.in_order()[3] is kept
        shown.act("Delete Cell")
        shown.until(lambda: len(shown.tab.names.to_list()) == 3)
        assert shown.tab.in_order()[2] is kept


def test_cells_are_added_moved_changed_deleted_and_brought_back(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        sources = lambda: [nb.source_of(cell) for cell in shown.cells]
        first = sources()
        shown.act("Move Cell Down")
        shown.until(lambda: sources() == [first[1], first[0], first[2]])
        shown.act("Delete Cell")
        shown.until(lambda: sources() == [first[1], first[2]])
        shown.act("Undo Delete Cell")
        shown.until(lambda: sources() == [first[1], first[0], first[2]])
        shown.act("Change to Code")
        shown.until(lambda: shown.cells[1]["cell_type"] == "code")
        shown.act("Insert Cell Above")
        shown.until(lambda: sources() == [first[1], "", first[0], first[2]] and shown.tab.chosen is shown.cells[1])


def test_a_picture_a_cell_draws_is_on_the_page(tmp_path):
    with Shown(tmp_path, ("code", f"show('image/png', '{PNG}')")) as shown:
        shown.act("Run Cell")
        shown.until(lambda: len(shown.docs()) == 2 and shown.docs()[1].images())
        shown.window._post(shown.window._save)
        shown.until(lambda: shown.saved()["cells"][0]["outputs"])
        assert shown.saved()["cells"][0]["outputs"][0]["data"]["image/png"] == PNG


def test_interrupt_and_a_kernel_that_dies(tmp_path):
    with Shown(tmp_path, ("code", "import time\nprint('on')\nfor _ in range(600): time.sleep(.1)"), ("code", "die()")) as shown:
        shown.act("Run Cell")
        shown.until(lambda: "on" in shown.page.split("\n"))
        shown.act("Interrupt")
        shown.until(lambda: "KeyboardInterrupt" in shown.page)
        shown.window._post(lambda: shown.window._notebooks.run(shown.tab, [shown.cells[1]]))
        shown.until(lambda: shown.tab.note_there.value and "has ended" in shown.tab.note.value)
        shown.act("Restart Kernel")
        shown.until(lambda: "idle" in shown.tab.state.value and not shown.tab.note_there.value)


def test_a_folder_not_trusted_runs_nothing(tmp_path):
    with Shown(tmp_path, *CELLS, trusted=False) as shown:
        shown.act("Run All Cells")
        shown.until(lambda: "trust" in shown.window.status.value)
        assert shown.window.trust_popup.open and not shown.tab.session.alive


def test_a_python_without_ipykernel_is_said_and_offered(tmp_path, monkeypatch):
    says = "import json; print(json.dumps({'say': 'missing', 'package': 'ipykernel'}))"
    monkeypatch.setattr(notebook_window, "kernel_command", lambda root: [sys.executable, "-c", says])
    asked = []
    with Shown(tmp_path, ("code", "1")) as shown:
        if shown.window._python is not None:
            monkeypatch.setattr(shown.window._python, "offer_package", lambda package, then: asked.append(package))
        shown.act("Run Cell")
        shown.until(lambda: "has no ipykernel" in shown.tab.note.value)
        shown.until(lambda: asked == ["ipykernel"] * (shown.window._python is not None))


def test_what_is_no_notebook_opens_as_text_and_says_why(tmp_path):
    (tmp_path / "bad.ipynb").write_text("<<<<<<< HEAD\n")
    window = build_window(open_workspace(tmp_path), tmp_path / "bad.ipynb")
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: "opens as text: it is not JSON" in window.status.value, 10)
            assert window._documents["bad.ipynb"].text == "<<<<<<< HEAD\n" and window.open_files.to_list() == ["bad.ipynb"]
    finally:
        window.close()


def test_a_text_left_open_hides_no_other_cell(tmp_path):
    with Shown(tmp_path, ("markdown", "<!-- open"), ("code", "evil()"), ("markdown", "# fine")) as shown:
        assert shown.docs(1)[0].text == "evil()" and shown.docs(2)[0].text == "fine"


def test_a_notebook_changed_on_the_disk_is_read_again_unless_it_was_edited(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        _write(tmp_path, ("code", "other"))
        shown.window._post(lambda: shown.window._reload_changed(["a.ipynb"]))
        shown.until(lambda: "other" in shown.page and len(shown.cells) == 1)
        shown.type("mine")
        shown.until(lambda: shown.window.unsaved_files())
        _write(tmp_path, ("code", "third"))
        shown.window._post(lambda: shown.window._reload_changed(["a.ipynb"]))
        shown.until(lambda: "changed on the disk" in shown.window.status.value)
        assert nb.source_of(shown.cells[0]) == "mine"


def test_a_closed_tab_keeps_its_edits_and_closing_the_window_asks(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        window = shown.window
        shown.type("# Other")
        shown.until(lambda: window.unsaved_files())
        window._post(lambda: window.open_files.erase(0))
        shown.until(lambda: "unsaved edits" in window.status.value)
        window._post(lambda: window._open("a.ipynb"))
        shown.until(lambda: window.current_file.value == "a.ipynb")
        assert nb.source_of(shown.cells[0]) == "# Other"
        asked = []
        window._post(lambda: asked.append(window._quitting.may_close()))
        shown.until(lambda: asked)
        assert asked == [False] and "a.ipynb" in window.qt_text.value
        window._post(lambda: window._write("a.ipynb"))
        shown.until(lambda: not window.unsaved_files())
        assert shown.saved()["cells"][0]["source"] == ["# Other"]


def test_a_renamed_notebook_keeps_its_tab_and_its_edits(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        window, tab = shown.window, shown.tab
        shown.type("# Other")
        shown.until(lambda: window.unsaved_files())
        window._post(lambda: window._moves._rename("a.ipynb", "b.ipynb", {}, [], []))
        shown.until(lambda: window.open_files.to_list() == ["b.ipynb"] and window.unsaved_files() == ["b.ipynb"])
        assert window._notebooks._tabs == {"b.ipynb": tab} and window.current_file.value == "b.ipynb"


def test_a_link_out_of_the_project_is_not_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    _write(outside, *CELLS)
    (project / "a.ipynb").symlink_to(outside / "a.ipynb")
    with prism.headless(window := build_window(open_workspace(project), project / "a.ipynb"), timeout=20) as app:
        app.wait_until(lambda: window.open_files.to_list(), 10)
        assert not window._notebooks.paths() and "read-only" in window.status.value
    window.close()


def _ran(shown, name, **args):
    """The command's answer, run on another thread as the MCP server runs it."""
    future = shown.window._runner.submit(shown.window.core.commands.run, name, **args)
    shown.until(future.done, 20)
    return future.result()


def test_an_agent_reads_cells_without_their_pictures(tmp_path):
    with Shown(tmp_path, *CELLS, ("code", f"show('image/png', '{PNG}')")) as shown:
        answer = _ran(shown, "notebook.run", path="a.ipynb", cells=["2", shown.cells[3]["id"]])
        assert answer["kernel"] == "idle" and [each["cell"] for each in answer["ran"]] == [2, 4]
        assert answer["ran"][0]["results"] == ["hello"] and answer["ran"][1]["results"] == ["[a picture: image/png, 1 kB] <shown>"]
        read = _ran(shown, "notebook.cells", path="a.ipynb", first=2, count=2)
        assert read["cells"] == 4 and [each["source"] for each in read["shown"]] == [CELLS[1][1], CELLS[2][1]]
        assert read["shown"][0]["run"] == 1 and read["shown"][1]["results"] == []


def test_an_agent_changes_cells_where_the_user_sees_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        first = shown.cells[0]["id"]
        assert _ran(shown, "notebook.edit", path="a.ipynb", cell=first, source="# New") == "cell 1 is changed"
        assert "cell 2 is new" in _ran(shown, "notebook.edit", path="a.ipynb", cell="1", source="y = 1", action="below")
        assert "deleted, 3 left" in _ran(shown, "notebook.edit", path="a.ipynb", cell="4", action="delete")
        shown.until(lambda: "New" in shown.page.split("\n") and "y = 1" in shown.page and "x + 1" not in shown.page)
        assert nb.source_of(shown.tab.chosen) == "# New" and shown.window.unsaved_files() == ["a.ipynb"]
        assert shown.saved()["cells"][0]["source"] == ["# Title\n", "\n", "words"]
        with pytest.raises(ValueError, match="no cell"):
            _ran(shown, "notebook.edit", path="a.ipynb", cell="9")


def test_an_agent_opens_a_notebook_of_the_project_and_no_other(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        _write(tmp_path, ("code", "2"), name="b.ipynb")
        assert _ran(shown, "notebook.cells", path="b.ipynb")["shown"][0]["source"] == "2"
        for path in ("gone.ipynb", "../a.ipynb", "/etc/passwd"):
            with pytest.raises(ValueError, match="no notebook"):
                _ran(shown, "notebook.cells", path=path)


def test_an_agent_cannot_run_in_a_folder_not_trusted_and_is_always_asked(tmp_path):
    with Shown(tmp_path, *CELLS, trusted=False) as shown:
        with pytest.raises(ValueError, match="trust"):
            _ran(shown, "notebook.run", path="a.ipynb")
        asks = {info.name: info.mutating for info in shown.window.core.commands.list() if info.name.startswith("notebook.")}
        assert asks == {"notebook.cells": False, "notebook.edit": True, "notebook.run": True}
