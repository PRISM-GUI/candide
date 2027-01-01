"""code.* over a fake language server: what is asked of it, and how its answers read."""

import concurrent.futures

import pytest

from candide.core import notebook
from candide.core.code_model import CodeModel, RenameError, Symbol, TextEdit
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.workspace import Workspace
from candide.plugins import code_tools
from candide.plugins.code_tools import CodeTools
from candide.plugins.symbol_graph import SymbolGraphPlugin

SOURCE = "def f():\n    pass\n\n\u00e9 = f()\n"


def _done(value=None, error=None):
    future = concurrent.futures.Future()
    future.set_exception(error) if error else future.set_result(value)
    return future


def _span(line, start, end):
    return Range(Position(line, start), Position(line, end))


class _Server:
    def __init__(self):
        self.asked = []
        self.places = [Location("a.py", _span(0, 4, 5))]
        self.edits = [TextEdit("a.py", _span(0, 4, 5), "g"), TextEdit("a.py", _span(3, 4, 5), "g")]
        self.symbols = [Symbol("f", "function", Location("a.py", _span(0, 4, 5)))]
        self.error = None

    def wait_ready(self, _timeout):
        return True

    def _answer(self, loc, value):
        self.asked.append(loc)
        return _done(value, self.error)

    def definition_async(self, loc):
        return self._answer(loc, self.places)

    def references_async(self, loc):
        return self._answer(loc, self.places)

    def kin_async(self, loc, kin):
        return self._answer(loc, self.kin.get(kin))

    def hover_async(self, loc):
        return self._answer(loc, "def f() -> None")

    def rename_async(self, loc, _new_name):
        return self._answer(loc, self.edits)

    def document_symbols_async(self, path):
        return self._answer(path, self.symbols)

    def workspace_symbols_async(self, query):
        return self._answer(query, self.symbols)


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text(SOURCE, encoding="utf-8")
    workspace, languages, server = Workspace(tmp_path), Languages.load_builtin(), _Server()
    documents = Documents(languages, workspace)
    core = Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)
    core.code_model.add_provider("python", server)
    CodeTools(core, SymbolGraphPlugin(core, None))
    return core, server, tmp_path


def test_a_definition_is_asked_at_the_name_on_the_line_and_read_with_its_code(project):
    core, server, _root = project

    assert core.commands.run("code.definition", path="a.py", line=4, symbol="f") == "a.py:1: def f():"
    assert server.asked[-1].range.start == Position(3, 4)
    assert core.documents.get("a.py") is None  # opened for the question only


def test_a_line_counted_a_little_wrong_finds_the_nearest_use(project):
    core, server, _root = project
    core.commands.run("code.describe", path="a.py", line=2, symbol="mod.f")
    assert server.asked[-1].range.start == Position(0, 4)


def test_a_name_that_is_not_there_or_a_silent_server_is_an_answer(project):
    core, server, _root = project
    assert core.commands.run("code.definition", path="a.py", line=1, symbol="zz") == "unavailable: zz is not in a.py"
    server.error = RenameError("not a name")
    said = core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="1")
    assert said == "unavailable: not a name"


def test_a_place_outside_the_project_is_named_and_not_read(project, tmp_path_factory):
    core, server, _root = project
    outside = tmp_path_factory.mktemp("lib") / "lib.py"
    outside.write_text("secret = 1\n")
    server.places = [Location(str(outside), _span(0, 0, 1))]
    assert core.commands.run("code.definition", path="a.py", line=1, symbol="f") == f"{outside}:1"


def test_symbols_and_the_outline_are_one_line_each(project):
    core, _server, _root = project
    assert core.commands.run("code.symbols", query="f") == "a.py:1 function f"
    assert core.commands.run("code.outline", path="a.py") == "1 function f"


def test_many_references_are_cut_with_their_number(project):
    core, server, _root = project
    server.places = server.places * 5
    said = core.commands.run("code.references", path="a.py", line=1, symbol="f", limit=2)
    assert said.splitlines() == ["a.py:1: def f():"] * 2 + ["... and 3 more"]


def test_what_overrides_a_name_is_told_or_that_the_server_does_not_know(project):
    core, server, _root = project
    server.kin = {"implementation": server.places}
    assert core.commands.run("code.implementations", path="a.py", line=1, symbol="f") == "a.py:1: def f():"
    server.kin = {}
    assert "does not know implementations" in core.commands.run("code.implementations", path="a.py", line=1, symbol="f")


def test_a_rename_writes_the_files_and_asks_the_user_first(project):
    core, _server, root = project
    assert {info.name: info.mutating for info in core.commands.list()}["code.rename"]
    said = core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="g")
    assert said == "Renamed 2 places in a.py"
    assert (root / "a.py").read_text(encoding="utf-8") == SOURCE.replace("f()", "g()")


def test_a_rename_over_unsaved_edits_is_refused_and_outside_files_stay(project, tmp_path_factory):
    core, server, root = project
    outside = tmp_path_factory.mktemp("lib") / "lib.py"
    outside.write_text("f = 1\n")
    server.edits = [TextEdit(str(outside), _span(0, 0, 1), "g")]
    assert core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="g") == "Renamed 0 places in no file"
    assert outside.read_text() == "f = 1\n"
    server.edits = [TextEdit("a.py", _span(0, 4, 5), "g")]
    core.documents.open("a.py")
    core.documents.change("a.py", "# mine\n" + SOURCE)
    said = core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="g")
    assert said == "refused: unsaved edits in a.py"
    assert (root / "a.py").read_text(encoding="utf-8") == SOURCE


def test_a_rename_that_cannot_write_one_file_says_which(project, monkeypatch):
    core, server, root = project
    (root / "b.py").write_text("f = 1\n", encoding="utf-8")
    server.edits = [TextEdit("a.py", _span(0, 4, 5), "g"), TextEdit("b.py", _span(0, 0, 1), "g")]
    write = code_tools.save_text

    def save(path, text):
        if path.name == "b.py":
            raise OSError(28, "No space left on device")
        write(path, text)

    monkeypatch.setattr(code_tools, "save_text", save)
    said = core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="g")
    assert said == "Renamed 1 places in a.py; not written: b.py"
    assert (root / "a.py").read_text(encoding="utf-8") == SOURCE.replace("def f", "def g")
    assert (root / "b.py").read_text(encoding="utf-8") == "f = 1\n"


def test_an_open_notebook_is_renamed_in_its_file_unless_it_has_unsaved_edits(project):
    core, server, root = project
    book = notebook.empty()
    notebook.set_source(book.cells[0], "f()")
    (root / "b.ipynb").write_bytes(notebook.write(book))
    line = (root / "b.ipynb").read_text().split("\n").index('    "f()"')
    server.edits = [TextEdit("b.ipynb", _span(line, 5, 6), "g"), TextEdit("b.ipynb.cells.py", _span(0, 0, 1), "g")]
    rename = lambda: core.commands.run("code.rename", path="a.py", line=1, symbol="f", new_name="g")
    core.documents.open_text("b.ipynb.cells.py", "python", "f()\nmine\n")
    assert rename() == "refused: unsaved edits in b.ipynb"
    core.documents.change("b.ipynb.cells.py", "f()\n")
    assert rename() == "Renamed 1 places in b.ipynb"
    assert notebook.source_of(notebook.read((root / "b.ipynb").read_bytes()).cells[0]) == "g()"


def test_a_server_that_rests_is_woken_for_a_search_by_name(project):
    core, server, _root = project
    server.asleep, server.wake = True, lambda: None
    server.wait_ready = lambda _timeout: setattr(server, "asleep", False) or True
    first = core.commands.run("code.symbols", query="f")
    assert first.startswith("a.py:1 function f\n") and "was just started" in first
    assert core.commands.run("code.symbols", query="f") == "a.py:1 function f"


def test_a_server_that_is_not_there_is_said_at_once_with_how_to_get_it(project):
    core, server, _root = project
    server.refusal, server.wait_ready, server.symbols = "verible is not installed: call it", lambda _timeout: False, []
    assert core.commands.run("code.definition", path="a.py", line=4, symbol="f") == "unavailable: verible is not installed: call it"
    assert core.commands.run("code.symbols", query="f") == "unavailable: verible is not installed: call it"
