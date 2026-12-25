"""Notebooks in a headless window, with a kernel that needs no Jupyter."""

import json
import pathlib
import sys

import prism
import pytest

from candide.app import build_window
from candide.core import notebook as nb
from candide.core.core import open_workspace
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
        self.app.wait_until(lambda: self.tab is not None and self.tab.headers, 10)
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

    @property
    def page(self):
        return self.tab.page.text

    def act(self, label):
        self.window._post(lambda: self.window._notebooks.act(label))

    def type(self, text):
        self.tab.code.set_text(text)

    def until(self, reached, seconds=15):
        self.app.wait_until(reached, seconds)

    def finished(self):
        self.until(lambda: self.tab.session is not None and not self.tab.session.busy and self.tab.gave and not self.tab.drawing)

    def saved(self):
        return json.loads(self.file.read_bytes())


CELLS = [("markdown", "# Title\n\nwords"), ("code", "x = 20\nprint('hello')"), ("code", "x + 1")]


def test_a_notebook_opens_as_a_page_and_nothing_runs(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        assert shown.page.split("\n")[:5] == ["Text", "Title", "words", "In [ ]", "x = 20"]
        assert shown.tab.code.text == "# Title\n\nwords" and not shown.tab.session.alive
        assert shown.window.notebook_menu_there.value and shown.window.current_path is None
        assert shown.window.status.value == "a.ipynb"


def test_run_and_go_down_through_a_notebook_then_save_it(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        for _ in CELLS:
            shown.act("Run Cell and Go Down")
        shown.until(lambda: len(shown.cells) == 4)
        shown.finished()
        shown.until(lambda: "hello" in shown.page and "21" in shown.page and "In [2]" in shown.page)
        assert shown.tab.chosen is shown.cells[3] and shown.window.unsaved_files() == ["a.ipynb"]
        shown.window._post(shown.window._save)
        shown.until(lambda: len(shown.saved()["cells"]) == 4)
        assert shown.saved()["cells"][2]["outputs"][0]["data"] == {"text/plain": ["21"]}
        shown.until(lambda: not shown.window.unsaved_files() and "idle" in shown.tab.state.value)


def test_typing_changes_the_cell_the_page_and_nothing_else(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        before = shown.file.read_text().splitlines()
        shown.window._post(lambda: shown.window._notebooks._follow(shown.tab, f"{shown.tab.secret}:cell:2"))
        shown.until(lambda: shown.tab.code.text == "x + 1")
        shown.type("x + 2")
        shown.until(lambda: "x + 2" in shown.page)
        shown.window._post(shown.window._save)
        shown.until(lambda: shown.saved()["cells"][2]["source"] == ["x + 2"])
        after = shown.file.read_text().splitlines()
        assert [line.strip() for line in after if line not in before] == ['"x + 2"']


def test_the_caret_in_the_page_chooses_the_cell(tmp_path):
    with Shown(tmp_path, *CELLS) as shown:
        shown.tab.page.set_caret(4, 0)
        shown.until(lambda: shown.tab.chosen is shown.cells[1])
        shown.until(lambda: shown.tab.about.value == "Cell 2 of 3, code")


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
        shown.until(lambda: shown.tab.page.images())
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
        assert asked == ["ipykernel"] * (shown.window._python is not None)


def test_what_is_no_notebook_opens_as_text_and_says_why(tmp_path):
    (tmp_path / "bad.ipynb").write_text("<<<<<<< HEAD\n")
    window = build_window(open_workspace(tmp_path), tmp_path / "bad.ipynb")
    try:
        with prism.headless(window, timeout=20) as app:
            app.wait_until(lambda: "opens as text: it is not JSON" in window.status.value, 10)
            assert window._documents["bad.ipynb"].text == "<<<<<<< HEAD\n" and window.open_files.to_list() == ["bad.ipynb"]
    finally:
        window.close()


def test_a_text_that_hides_the_next_cell_is_shown_as_written(tmp_path):
    with Shown(tmp_path, ("markdown", "<!-- open"), ("code", "evil()"), ("markdown", "# fine")) as shown:
        assert sorted(shown.tab.headers) == [0, 1, 2]
        assert "evil()" in shown.page.split("\n") and "fine" in shown.page.split("\n")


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
        assert shown.tab.code.text == "# New" and shown.window.unsaved_files() == ["a.ipynb"]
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
