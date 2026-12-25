"""What basedpyright says of a notebook nobody opened: it reads it, and counts the lines in each cell."""

import shutil
import sys
import time
from pathlib import Path

import pytest

from candide.core import notebook as nb
from candide.core.code_model import RenameError
from candide.core.edits import apply_edits
from candide.core.location import Location, Position, Range
from candide.lsp.session import LspSession

_SERVER = shutil.which("basedpyright-langserver") or str(Path(sys.executable).with_name("basedpyright-langserver"))
_AT = Location("used.py", Range(Position(0, 5), Position(0, 5)))


@pytest.fixture
def project(tmp_path):
    (tmp_path / "used.py").write_text("def rate():\n    return 1\n")
    book = nb.empty()
    cells = [("markdown", "# rate"), ("code", "from used import rate\nvalue = rate()"), ("code", "é = '𝄞'; print(value, rate())")]
    book.cells[:] = [nb.new_cell(book, *cell) for cell in cells]
    (tmp_path / "a.ipynb").write_bytes(nb.write(book))
    return tmp_path


@pytest.fixture
def server(project):
    session = LspSession([_SERVER, "--stdio"], project, {}, lambda *_: None, lambda _status: None)
    session.start()
    session.open("used.py", "python", (project / "used.py").read_text(), 0)
    until = time.monotonic() + 30  # it reads the project after it started
    while time.monotonic() < until and not any(place.path == "a.ipynb" for place in session.references_async(_AT).result(30)):
        time.sleep(0.2)
    yield session
    session.stop()


@pytest.mark.timeout(60)
def test_a_name_used_in_a_closed_notebook_is_found_and_renamed_there(project, server):
    text = (project / "a.ipynb").read_text()
    places = [place.range for place in server.references_async(_AT).result(30) if place.path == "a.ipynb"]
    lines = text.split("\n")
    assert [lines[at.start.line].encode("utf-16-le")[2 * at.start.character : 2 * at.end.character].decode("utf-16-le") for at in places] == ["rate"] * 3

    edits = [edit for edit in server.rename_async(_AT, "speed").result(30) if edit.path == "a.ipynb"]
    cells = nb.read(apply_edits(text, edits).encode()).cells
    assert [nb.source_of(cell) for cell in cells] == ["# rate", "from used import speed\nvalue = speed()", "é = '𝄞'; print(value, speed())"]


@pytest.mark.timeout(60)
def test_a_notebook_that_is_no_more_as_the_server_read_it_is_not_changed(project, server, monkeypatch):
    monkeypatch.setattr(server._path._notebooks, "in_file", lambda *_: None)
    with pytest.raises(RenameError, match="a.ipynb changed meanwhile"):
        server.rename_async(_AT, "speed").result(30)
    assert Position(0, 0) in [place.range.start for place in server.references_async(_AT).result(30) if place.path == "a.ipynb"]
