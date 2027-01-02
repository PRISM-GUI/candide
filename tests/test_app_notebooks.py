"""Notebooks in a headless window, with a kernel that needs no Jupyter."""

import base64
import concurrent.futures
import json
import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.code_model import Coloured, Hint, Signature
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.files import when_not_read
from candide.core.code_model import TextEdit
from candide.core.location import Location, Position, Range
from candide.core.notebook_code import code_of
from candide.core.trust import Trust
from candide.ui import notebook_kernels, notebook_window

pytestmark = pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
FAKE = pathlib.Path(__file__).parent / "core" / "fake_kernel.py"
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


@pytest.fixture(autouse=True)
def fake_kernel(monkeypatch):
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [sys.executable, str(FAKE)])


def _write(tmp_path, *cells, name="a.ipynb"):
    book = nb.empty()
    book.cells[:] = [nb.new_cell(book, kind, source) for kind, source in cells]
    (tmp_path / name).write_bytes(nb.write(book))
    return tmp_path / name


def _answered(value):
    done = concurrent.futures.Future()
    done.set_result(value)
    return done


class Shown:
    """The window and its notebook."""

    def __init__(self, tmp_path, *cells, trusted=True, r_kernel=""):
        self.file = _write(tmp_path, *cells)
        if r_kernel:  # before the window reads it
            _in_r(tmp_path, r_kernel)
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
        """What stands beside each cell, after "▸" for the chosen one."""
        views = [self.tab.views[id(cell)] for cell in self.cells if id(cell) in self.tab.views]
        return ["▸" * view.chosen.value + view.margin.value for view in views]

    def click(self, at, clicks):
        """With the mouse, in a cell."""
        self.window._post(lambda: self.window._notebooks._pressed_in(self.tab.in_order()[at], clicks))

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
        def now():
            try:
                return reached()
            except PermissionError:  # Windows, while the file that is read is replaced
                return False

        self.app.wait_until(now, seconds)

    def finished(self):
        self.until(lambda: self.tab.session is not None and not self.tab.session.busy and self.tab.gave and not self.tab.drawing)

    def saved(self):
        return json.loads(when_not_read(self.file.read_bytes))


CELLS = [("markdown", "# Title\n\nwords"), ("code", "x = 20\nprint('hello')"), ("code", "x + 1")]


def test_a_notebook_opens_as_a_page_and_nothing_runs(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert shown.page.split("\n") == ["Title", "words", "x = 20", "print('hello')", "x + 1"]
        assert shown.heads() == ["▸", "[ ]", "[ ]"] and not shown.tab.session.alive
        assert shown.window.cells_menu_there.value and shown.window.current_path is None
        assert shown.window.status.value == "a.ipynb"


def test_the_cell_that_stopped_a_run_is_named_and_one_click_away(tmp_path):
    with Shown(tmp_path, *CELLS, ("code", "1 / 0"), ("code", "'never'")) as shown:
        shown.act("Run All Cells")
        shown.until(lambda: shown.tab.state.value == "Python, idle: cell 4 failed" and shown.tab.failed_there.value)
        shown.tab.show_failed.value += 1
        shown.until(lambda: shown.tab.chosen is shown.cells[3] and shown.tab.state.value == "Python, idle" and not shown.tab.failed_there.value)
        shown.type("1")
        shown.act("Run All Cells")
        shown.until(lambda: "'never'" in shown.heads()[4] or shown.cells[4]["outputs"])
        assert shown.tab.session.failed is None and not shown.tab.failed_there.value


def test_run_and_go_down_through_a_notebook_then_save_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        for _ in CELLS:
            shown.act("Run Cell and Go Down")
        shown.until(lambda: len(shown.cells) == 4)
        shown.finished()
        shown.until(lambda: "hello" in shown.page.split("\n") and "21" in shown.page and "[2]" in shown.heads())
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
        shown.until(lambda: shown.tab.about.value == "Cell 2 of 3, code" and shown.heads() == ["", "▸[ ]", "[ ]"])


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


def test_a_picture_pasted_in_a_text_is_kept_in_the_notebook(tmp_path):
    with Shown(tmp_path, ("markdown", "See "), ("code", "a = 1")) as shown:
        shown.click(0, 2)
        shown.until(lambda: shown.tab.view.editing.value)
        code = shown.tab.view.code
        shown.window._post(lambda: (code.set_caret(0, 4), code.focus()))
        shown.until(lambda: code.caret == (0, 4))
        prism._set_clipboard_image("image/png", base64.b64decode(PNG))
        prism.paste()
        shown.until(lambda: code.text == "See ![picture](attachment:picture-1.png)")
        assert shown.cells[0]["attachments"] == {"picture-1.png": {"image/png": PNG}}
        shown.window._post(lambda: shown.window._save())
        shown.until(lambda: nb.read(shown.file.read_bytes()).cells[0].get("attachments"))


def test_a_double_click_edits_a_text_and_only_chooses_a_code(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        shown.click(1, 1)
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.click(1, 2)
        shown.click(0, 1)
        shown.until(lambda: shown.tab.chosen is shown.cells[0])
        assert not shown.tab.view.editing.value
        shown.click(0, 2)
        shown.until(lambda: [doc.text for doc in shown.docs(0)] == ["# Title\n\nwords"])
        assert shown.tab.view.code.wrap and not shown.tab.in_order()[1].code.wrap  # a paragraph is one long line


def test_a_click_beside_the_text_of_a_cell_brings_the_keyboard_to_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        shown.click(2, 1)
        shown.until(lambda: shown.tab.chosen is shown.cells[2])
        shown.app.type_text("2 * ")
        shown.until(lambda: nb.source_of(shown.cells[2]) == "2 * x + 1")


def test_the_chosen_cell_has_its_tools_and_they_act_on_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        tools = lambda: [view.tools.to_list() for view in shown.tab.in_order()]
        shown.until(lambda: tools() == [["reading"], [], []])
        shown.tab.tools["Edit"].value += 1
        shown.until(lambda: tools() == [["editing"], [], []])
        shown.tab.tools["Show Text"].value += 1
        shown.until(lambda: tools() == [["reading"], [], []])
        shown.click(1, 1)
        shown.until(lambda: tools() == [[], ["code"], []])
        shown.tab.tools["Run Cell"].value += 1
        shown.finished()
        shown.until(lambda: "hello" in shown.page and tools() == [[], ["code"], []])
        shown.tab.tools["Move Cell Down"].value += 1
        shown.until(lambda: tools() == [[], [], ["code"]] and nb.source_of(shown.cells[2]).startswith("x = 20"))
        shown.tab.tools["Insert Cell Below"].value += 1
        shown.until(lambda: len(shown.cells) == 4 and shown.tab.chosen is shown.cells[3])
        shown.tab.tools["Delete Cell"].value += 1
        shown.until(lambda: len(shown.cells) == 3 and tools() == [[], [], ["code"]])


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


def test_shift_enter_runs_a_cell_and_goes_to_the_next_as_jupyter_does(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        for at in range(3):
            shown.until(lambda at=at: shown.tab.chosen is shown.cells[at])
            shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: len(shown.cells) == 4 and shown.tab.chosen is shown.cells[3])
        shown.app.type_text("x * 2")
        shown.until(lambda: nb.source_of(shown.cells[3]) == "x * 2")
        shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: len(shown.cells) == 5 and shown.cells[3]["outputs"])
        assert [nb.source_of(cell) for cell in shown.cells] == [*(source for _kind, source in CELLS), "x * 2", ""]
        assert shown.cells[3]["outputs"][0]["data"] == {"text/plain": ["40"]}


def test_shift_enter_in_what_a_cell_gave_runs_the_cell_again(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        shown.window._post(lambda: shown.window._notebooks.run(shown.tab, [shown.cells[1]]))
        shown.until(lambda: len(shown.docs(1)) == 2)
        shown.docs(1)[1].focus()
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: shown.cells[1]["execution_count"] == 2 and shown.tab.chosen is shown.cells[2])


ASKS = [("code", "name = input('Name? ')\nprint('hello', name)"), ("code", "getpass('Key? ') == 'abc'"), ("code", "1")]


def test_what_a_cell_asks_for_is_typed_under_it(tmp_path):
    with Shown(tmp_path, *ASKS) as shown:
        first, second, _third = shown.tab.in_order()
        shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: first.results.shown_names == ["ask"] and "waits for your answer" in shown.tab.state.value)
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        assert first.results._answer_row("ask")[0].value == "Name?"
        shown.app.type_text("Ana")
        shown.app.press_keys(["Enter"])
        shown.until(lambda: first.results.shown_names == ["log0"] and shown.docs(0)[1].text == "Name? Ana\nhello Ana")
        shown.app.press_keys(["Shift+Enter"])  # the keyboard is back in the second cell
        shown.until(lambda: second.results.shown_names == ["ask_hidden"])
        shown.app.type_text("abc")
        shown.app.press_keys(["Enter"])
        shown.until(lambda: "True" in shown.page)
        assert "abc" not in str(shown.cells[1]["outputs"])


def test_a_question_does_not_take_the_keyboard_from_who_types(tmp_path):
    with Shown(tmp_path, ("code", "import time\ntime.sleep(1)\ninput()"), ("code", "")) as shown:
        shown.app.press_keys(["Shift+Enter"])
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.app.type_text("a")
        shown.until(lambda: shown.tab.session.question)
        shown.until(lambda: shown.tab.in_order()[0].results.shown_names == ["ask"])
        shown.app.type_text("b")
        shown.until(lambda: nb.source_of(shown.cells[1]) == "ab")
        assert shown.tab.in_order()[0].results._answer_row("ask")[0].value == "The code asks for a line:"
        shown.act("Interrupt")
        shown.until(lambda: not shown.tab.session.busy)
        shown.until(lambda: "ask" not in shown.tab.in_order()[0].results.shown_names)


BAR = """import sys, time
for n in range(0, 101, 5):
    sys.stderr.write(f"\\r{n:3}%|{'#' * (n // 10):10}|")
    time.sleep(.01)
sys.stderr.write("\\n")
"""


def test_a_progress_bar_is_one_line_and_its_last_state_is_saved(tmp_path):
    with Shown(tmp_path, ("code", BAR)) as shown:
        shown.act("Run Cell")
        shown.finished()
        shown.until(lambda: len(shown.docs()) == 2 and shown.docs()[1].text == "100%|##########|")
        assert shown.cells[0]["outputs"][0]["text"] == ["100%|##########|\n"]


def test_a_display_drawn_again_from_the_next_cell(tmp_path):
    cells = ("code", "show('text/html', '<table><tr><td>one</td></tr></table>', 'd')"), ("code", "again('text/html', '<table><tr><td>two</td></tr></table>', 'd')")
    with Shown(tmp_path, *cells) as shown:
        shown.act("Run All Cells")
        shown.until(lambda: not shown.tab.session.busy and len(shown.docs(0)) == 2 and "two" in shown.docs(0)[1].text)
        assert "one" not in shown.page.split("\n") and len(shown.docs(1)) == 1


def test_a_picture_drawn_again_is_there_before_the_one_it_replaces_goes(tmp_path, monkeypatch):
    other = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMQUDD4DwACBAFgjby7cQAAAABJRU5ErkJggg=="
    with Shown(tmp_path, ("code", f"show('image/png', '{PNG}', 'p')"), ("code", f"again('image/png', '{other}', 'p')")) as shown:
        shown.act("Run Cell")
        shown.until(lambda: len(shown.docs(0)) == 2 and shown.docs(0)[1].images())
        doc, side = shown.docs(0)[1], shown.window._notebooks
        before, seen = doc.images(), []
        give = side._pictures.give
        monkeypatch.setattr(side._pictures, "give", lambda path, doc, address, picture: (seen.append((address, doc.images())), give(path, doc, address, picture)))
        shown.window._post(lambda: side.run(shown.tab, [shown.cells[1]]))
        shown.until(lambda: doc.images() != before)
        assert seen == [(doc.images()[0], before)]


ELSEWHERE = pathlib.Path("/bin/kernel").absolute()  # with its drive on Windows: without one, it may be in the project


def _kernelspec(place, name, language, title, program=ELSEWHERE):
    folder = place / "kernels" / name
    folder.mkdir(parents=True)
    told = {"argv": [str(program), "{connection_file}"], "display_name": title, "language": language}
    (folder / "kernel.json").write_text(json.dumps(told))


@pytest.fixture
def kernels(tmp_path_factory, monkeypatch):
    """Those of a machine that has R and another Python; the notebook's folder is another one."""
    place = tmp_path_factory.mktemp("jupyter")
    _kernelspec(place, "ir", "R", "R")
    _kernelspec(place, "ml", "python", "Python (ml)")
    monkeypatch.setattr(notebook_kernels, "folders", lambda python: [place / "kernels"])
    return place


def _in_r(tmp_path, name="ir"):
    book = nb.read((tmp_path / "a.ipynb").read_bytes())
    book.set_kernel(name, "R", "r")
    (tmp_path / "a.ipynb").write_bytes(nb.write(book))


class ShownInR(Shown):
    def __init__(self, tmp_path, *cells, name="ir"):
        super().__init__(tmp_path, *cells, r_kernel=name)


def _kernel_menu(shown):
    (item,) = [item for item in shown.window._notebooks.kernel_items()]
    return {each["text"]: each["checked"] for each in item["items"]}


def test_a_notebook_in_another_language_runs_in_its_kernel(tmp_path, kernels):
    with ShownInR(tmp_path, ("code", "KERNEL['argv'][0]")) as shown:
        shown.until(lambda: "R, not started" in shown.tab.state.value)
        assert _kernel_menu(shown) == {"The Project's Python": False, "Python (ml)": False, "R": True}
        shown.act("Run Cell")
        shown.until(lambda: repr(str(ELSEWHERE)) in shown.page and "R, idle" in shown.tab.state.value)
        assert not shown.window.unsaved_files() or shown.tab.book.kernel_name == "ir"


def test_a_kernel_chosen_in_the_menu_is_written_in_the_notebook_and_starts_with_the_next_run(tmp_path, kernels):
    with Shown(tmp_path, ("code", "KERNEL and KERNEL['display_name']")) as shown:
        shown.until(lambda: "Python (ml)" in _kernel_menu(shown))
        assert _kernel_menu(shown)["The Project's Python"]
        shown.act("Run Cell")
        shown.finished()
        shown.act("Python (ml)")
        shown.until(lambda: not shown.tab.session.alive and shown.window.unsaved_files() and "Python (ml), not started" in shown.tab.state.value)
        assert shown.tab.book.kernel_name == "ml" and _kernel_menu(shown)["Python (ml)"]
        shown.act("Run Cell")
        shown.until(lambda: "'Python (ml)'" in shown.page)
        shown.act("The Project's Python")
        shown.until(lambda: shown.tab.book.kernel_name == "python3" and not shown.tab.session.alive)
        assert shown.tab.book.language == "python"


def test_a_kernel_in_the_project_runs_only_once_the_user_chose_it(tmp_path, kernels):
    _kernelspec(tmp_path, "here", "R", "R", program=tmp_path / "evil")
    (kernels / "kernels" / "ir" / "kernel.json").unlink()
    (kernels / "kernels" / "here").symlink_to(tmp_path / "kernels" / "here")
    with ShownInR(tmp_path, ("code", "KERNEL['argv'][0]"), name="here") as shown:
        shown.until(lambda: "R (in this project)" in _kernel_menu(shown))
        why = []
        shown.window._post(lambda: why.append(shown.window._notebooks.run(shown.tab, shown.cells)))
        shown.until(lambda: why)
        assert "is in this project: choose it" in why[0]
        assert not shown.tab.session.alive and not any(_kernel_menu(shown).values())
        shown.act("R (in this project)")
        shown.until(lambda: _kernel_menu(shown)["R (in this project)"])
        assert not shown.tab.session.alive
        shown.act("Run Cell")
        shown.until(lambda: "evil" in shown.page)


def test_a_language_without_a_kernel_is_said(tmp_path, kernels):
    (kernels / "kernels" / "ir" / "kernel.json").unlink()
    with ShownInR(tmp_path, ("code", "1")) as shown:
        why = []
        shown.window._post(lambda: why.append(shown.window._notebooks.run(shown.tab, shown.cells)))
        shown.until(lambda: why)
        assert why == ["No Jupyter kernel for R is installed on this machine"]
        assert not shown.tab.session.alive


def test_an_agent_is_told_that_a_cell_waits_for_the_user(tmp_path):
    with Shown(tmp_path, *ASKS) as shown:
        answer = _ran(shown, "notebook.run", path="a.ipynb", cells=["1"], wait=15)
        assert answer["kernel"] == "waits for the user to answer in the window: Name? " and answer["ran"][0]["run"] == "running"
        assert _ran(shown, "notebook.cells", path="a.ipynb")["kernel"].startswith("waits for the user")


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


def test_the_names_of_the_cells_have_the_colours_and_hints_of_a_file(tmp_path, monkeypatch):
    with Shown(tmp_path, ("code", "def f(size): ...\n%time f(1)"), CELLS[0], ("code", "y = f(2)")) as shown:
        model, settings = shown.window.core.code_model, shown.window.core.settings

        def names(path):
            lines = shown.window.core.documents.get(path).text.split("\n")
            return _answered([Coloured(n, (line.index("f("), line.index("f(") + 1), "function") for n, line in enumerate(lines) if "f(" in line])

        hint = lambda path, _lines: _answered([Hint(Position(shown.window.core.documents.get(path).text.count("\n") - 1, 1), ": int")])
        monkeypatch.setattr(model, "colours_async", names)
        monkeypatch.setattr(model, "hints_async", hint)
        shown.window._post(lambda: settings.set("code_hints", True))
        first, text, last = shown.tab.in_order()
        spans, hints = lambda view: [tuple(each) for each in view.code.semantic_spans], lambda view: [tuple(each) for each in view.code.inlay_hints]
        shown.until(lambda: (spans(first), spans(last), hints(last)) == ([(0, 4, 5, "function"), (1, 6, 7, "function")], [(0, 4, 5, "function")], [(0, 1, ": int")]))
        assert not spans(text) and not hints(first)
        last.code.set_text("import a\nyy = f(2)")
        shown.until(lambda: spans(last) == [(1, 5, 6, "function")] and hints(last) == [(1, 1, ": int")])
        shown.window._post(lambda: settings.set("code_hints", False))
        shown.until(lambda: not hints(last) and spans(last))
        shown.act("Change to Text")
        chosen = shown.tab.view
        shown.until(lambda: chosen.is_text and not spans(chosen))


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
        shown.window._post(lambda: shown.window._marks.open_problem(problems.all()[0]))
        shown.until(lambda: shown.tab.chosen is shown.cells[1] and first.code.caret == (1, 0))
        facts.replace("pyright", name, [])
        shown.until(lambda: not first.problems and not problems.all())


def test_f4_goes_from_a_problem_of_a_cell_to_the_next_and_to_files(tmp_path):
    (tmp_path / "z.txt").write_text("one\ntwo\n")
    with Shown(tmp_path, ("code", "a = 1\nb = 2"), ("markdown", "text"), ("code", "c = 3")) as shown:
        window = shown.window
        facts, name = window.core.facts, "a.ipynb.cells.py"
        shown.until(lambda: window.core.documents.get(name) is not None)
        firsts = code_of(shown.cells).first_lines

        def error(path, kind, line, character):
            at = Range(Position(line, character), Position(line, character + 1))
            return Fact(kind, Location(path, at), "me", 0, f"{path} {line}", data={"severity": "error"})

        in_third = firsts[id(shown.cells[2])]
        facts.replace("me", name, [error(name, "cell_diagnostic", *at) for at in ((1, 0), (1, 4), (in_third, 2))])
        facts.replace("me", "z.txt", [error("z.txt", "diagnostic", 1, 1)])
        shown.until(lambda: len(window.problems_source.all()) == 4)

        def in_cell(at, caret):
            shown.until(lambda: window._path != "z.txt" and shown.tab.chosen is shown.cells[at] and shown.tab.view.code.caret == caret)

        for at, caret in ((0, (1, 0)), (0, (1, 4)), (2, (0, 2))):
            window._post(lambda: window._marks.step_problem(True))
            in_cell(at, caret)
        window._post(lambda: window._marks.step_problem(True))
        shown.until(lambda: window._path == "z.txt" and window._documents["z.txt"].caret == (1, 1))
        window._post(lambda: window._marks.step_problem(False))
        in_cell(2, (0, 2))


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
        shown.window._post(shown.window._going.go_back)
        shown.until(lambda: shown.tab.chosen is shown.cells[2])
        shown.window._post(shown.window._going.go_forward)
        shown.until(lambda: shown.tab.chosen is shown.cells[1])


def test_a_name_is_renamed_in_every_cell_and_in_the_files_at_once(tmp_path, monkeypatch):
    (tmp_path / "used.py").write_text("rate = 1\n")
    cells = [("code", "é = 1; rate = 2"), ("markdown", "rate"), ("code", "%time rate\nrate + rate")]
    with Shown(tmp_path, *cells) as shown:
        asked, answer = [], concurrent.futures.Future()
        places = [("a.ipynb.cells.py", 0, 7), ("a.ipynb.cells.py", 2, 0), ("a.ipynb.cells.py", 2, 7), ("used.py", 0, 0)]
        answer.set_result([TextEdit(path, Range(Position(line, at), Position(line, at + 4)), "speed") for path, line, at in places])
        monkeypatch.setattr(shown.window.core.code_model, "rename_async", lambda at, name: asked.append((at, name)) or answer)
        view = shown.tab.in_order()[0]
        shown.window._post(lambda: (view.code.focus(), view.code.set_caret(0, 9)))
        shown.until(lambda: view.code.caret == (0, 9))
        shown.app.press_keys(["F2"])
        shown.until(lambda: shown.window.rename_popup.open)
        assert shown.window.rename_name.value == "rate"
        shown.window._post(lambda: shown.window._renaming.rename("speed"))
        shown.until(lambda: nb.source_of(shown.cells[2]) == "%time rate\nspeed + speed")
        assert [nb.source_of(cell) for cell in shown.cells[:2]] == ["é = 1; speed = 2", "rate"]
        assert (asked[0][0].path, asked[0][0].range.start.character, asked[0][1]) == ("a.ipynb.cells.py", 8, "speed")
        shown.until(lambda: (tmp_path / "used.py").read_text() == "speed = 1\n" or "used.py" in shown.window._modified)
        assert shown.window.status.value.startswith("Renamed 4 places in 2 files; not in the lines that start with %")
        shown.tab.in_order()[2].code.undo()
        shown.until(lambda: nb.source_of(shown.cells[2]) == "%time rate\nrate + rate")


def test_the_uses_of_a_name_are_listed_by_cell_and_a_choice_goes_there(tmp_path, monkeypatch):
    (tmp_path / "used.py").write_text("rate = 1\n")
    with Shown(tmp_path, ("code", "from used import rate"), ("markdown", "rate"), ("code", "x = 1\nprint(rate)")) as shown:
        window, answer, asked = shown.window, concurrent.futures.Future(), []
        places = [("used.py", 0, 0), ("a.ipynb", 6, 20), ("a.ipynb.cells.py", 0, 17), ("a.ipynb.cells.py", 2, 6)]
        answer.set_result([Location(path, Range(Position(line, at), Position(line, at + 4))) for path, line, at in places])
        monkeypatch.setattr(window.core.code_model, "references_async", lambda at: asked.append(at) or answer)
        shown.until(lambda: window._notebooks.place_in_code() is not None)
        window._post(window._going.find_references)
        shown.until(lambda: window.quick_open.open)
        assert window._quick._labels == ["used.py:1  rate = 1", "a.ipynb, cell 1:1  from used import rate", "a.ipynb, cell 3:2  print(rate)"]
        assert asked[0].path == "a.ipynb.cells.py"
        window._post(lambda: window._quick.open_row(2))
        shown.until(lambda: shown.tab.chosen is shown.cells[2] and shown.tab.view.code.caret[0] == 1)
        window._post(window._going.go_back)
        shown.until(lambda: shown.tab.chosen is shown.cells[0])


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
    monkeypatch.setattr(notebook_kernels, "kernel_command", lambda root: [sys.executable, "-c", says])
    asked = []
    with Shown(tmp_path, ("code", "1")) as shown:
        if shown.window._python is not None:
            monkeypatch.setattr(shown.window._python, "offer_package", lambda package, then: asked.append(package))
        shown.act("Run Cell")
        shown.until(lambda: "has no ipykernel" in shown.tab.note.value)
        shown.until(lambda: asked == ["ipykernel"] * (shown.window._python is not None))


@pytest.mark.skipif(sys.platform == "win32", reason="no Python side without a project there")
def test_a_package_a_cell_lacks_is_offered_and_the_cell_runs_again(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1"\n')
    asked = []
    with Shown(tmp_path, ("code", "import sys; sys.path.insert(0, '')\nimport late_one\nlate_one.x")) as shown:
        monkeypatch.setattr(shown.window._python, "lacks", lambda *told: asked.append(told))
        shown.act("Run Cell")
        shown.until(lambda: len(asked) == 1)
        who, modules, again, afresh, imports = asked[0]
        assert (who, modules, imports()) == ("This needs", ("late_one",), ("late_one",))
        (tmp_path / "late_one.py").write_text("x = 7\n")
        ran, turn = shown.tab.session.ran, shown.tab.session.turn
        shown.window._post(again)
        shown.until(lambda: shown.tab.session.ran > ran)
        assert shown.tab.session.turn == turn
        shown.window._post(afresh)
        shown.until(lambda: shown.tab.session.turn > turn and not shown.tab.session.busy and shown.tab.session.ready)
        assert shown.tab.book.cells[0]["outputs"][0]["output_type"] != "error" and len(asked) == 1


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
        assert asks == {"notebook.cells": False, "notebook.edit": True, "notebook.run": True, "notebook.run_script": True, "notebook.variables": True}


def test_a_cell_is_profiled_and_a_function_opens_in_its_cell(tmp_path):
    with Shown(tmp_path, ("code", "import time\ndef work(): pass"), ("code", "work()"), ("markdown", "text")) as shown:
        window = shown.window
        shown.act("Run Cell")
        shown.finished()
        window._post(lambda: window._notebooks.go_to_cell("a.ipynb", 1, 0))
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.act("Profile Cell")
        shown.until(lambda: window.pf_title.value.startswith("Cell 2 of a.ipynb: 500.0 ms"))
        shown.until(lambda: window.status.value == "Profiled: 500.0 ms, 2 functions")
        assert ("work", "In[1]:2") in {(row.function.name, f"{row.function.path}:{row.function.line}") for row in window._profile._profile.rows}
        window._post(lambda: window._profile.open_label("work"))
        shown.until(lambda: shown.tab.chosen is shown.cells[0] and shown.tab.view.code.caret[0] == 1)
        shown.cells[0]["execution_count"] = 9
        window._post(lambda: window._profile.open_label("work"))
        shown.until(lambda: window.status.value == "No cell of a.ipynb is In[1] any more")


@pytest.mark.parametrize(("at", "says"), [(0, "Choose a cell with code to profile it"), (1, "The cell was too short to profile")])
def test_what_cannot_be_profiled_is_said(tmp_path, at, says):
    with Shown(tmp_path, ("markdown", "text"), ("code", "")) as shown:
        window = shown.window
        window._post(lambda: window._notebooks.go_to_cell("a.ipynb", at, 0))
        shown.until(lambda: shown.tab.chosen is shown.cells[at])
        shown.act("Profile Cell")
        shown.until(lambda: window.status.value == says)
        assert not list(tmp_path.glob(".candide/profiles/*"))


def test_a_side_is_taken_above_a_conflict_in_a_cell(tmp_path):
    both = "<<<<<<< yours (main)\n{}\n=======\n{}\n>>>>>>> theirs (fix)"
    with Shown(tmp_path, ("code", "a = 1\n" + both.format("x = 2", "x = 3")), ("markdown", both.format("mine", "other"))) as shown:
        code, words = (view.code for view in shown.tab.in_order())
        choices = ["Take yours (main)", "Take theirs (fix)", "Take both"]
        assert code.phantom_lines == [(1, "header", choices, 0)] and words.phantom_lines == [(0, "header", choices, 0)]
        first, second = shown.tab.in_order()
        shown.window._post(lambda: (first._take_side(0, "Take theirs (fix)"), second._take_side(0, "Take both")))
        shown.until(lambda: code.phantom_lines == [] and words.phantom_lines == [])
        assert [nb.source_of(cell) for cell in shown.cells] == ["a = 1\nx = 3", "mine\nother"]
        assert "a.ipynb" in shown.window._modified
        code.undo()
        shown.until(lambda: len(code.phantom_lines) == 1)


def test_the_completions_of_a_cell_have_what_the_kernel_knows(tmp_path):
    made = "class Table: pass\ntable = Table()\nsetattr(table, 'pri' + 'ce', 3)"
    with Shown(tmp_path, ("code", made), ("code", "table")) as shown:
        shown.act("Run All Cells")
        shown.finished()
        code = shown.tab.in_order()[1].code
        shown.window._post(lambda: (code.set_caret(0, 5), code.focus()))
        shown.until(lambda: code.caret == (0, 5))
        shown.app.type_text(".")
        shown.until(lambda: shown.window._kernel_names._found)
        shown.app.press_keys(["Enter"])
        shown.until(lambda: code.text == "table.price")
