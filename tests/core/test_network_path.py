"""Text that anyone may have written never makes the disk look at another computer: on Windows that
look sends the user's login there."""

import os
import pathlib

import pytest

from candide.core.place import Place, place_of
from candide.core.workspace import is_network_path
from candide.plugins import ci_log
from candide.plugins.compiler_column import CompiledSources
from candide.ui import go_to_place
from candide.ui.console_links import file_url_target, find_links
from candide.ui.terminal_window import _plain_file

ELSEWHERE = [
    r"\\server\share\x.py",
    "//server/share/x.py",
    r"\/server\share\x.py",
    r"\\?\UNC\server\share\x.py",
    r"\\.\pipe\x.py",
    r"\??\UNC\server\share\x.py",
]


@pytest.fixture
def looked(monkeypatch):
    """Every path the disk is asked about."""
    seen, stat = [], os.stat

    def noted(call):
        return lambda path, *args, **kwargs: (seen.append(str(path)), call(path, *args, **kwargs))[1]

    monkeypatch.setattr(os, "stat", noted(stat))
    monkeypatch.setattr(pathlib.Path, "stat", noted(pathlib.Path.stat))
    monkeypatch.setattr(pathlib.Path, "is_file", noted(pathlib.Path.is_file))
    monkeypatch.setattr(pathlib.Path, "read_text", noted(pathlib.Path.read_text))
    return seen


def _elsewhere(seen):
    return [path for path in seen if "server" in path or "pipe" in path]


class _Window:
    def __init__(self, root):
        self.core = type("Core", (), {"workspace": type("Workspace", (), {"root": root, "files": lambda _self: ["other.py"]})()})()
        self._recent = []


@pytest.mark.parametrize("path", ELSEWHERE)
def test_a_path_of_another_computer_is_known_by_its_text(path):
    assert is_network_path(path)


@pytest.mark.parametrize("path", ["", "a.py", "/usr/lib/a.py", "C:\\p\\a.py", "C:/p/a.py", "../a.py", "a//b.py"])
def test_a_path_of_this_computer_is_not(path):
    assert not is_network_path(path)


@pytest.mark.parametrize("path", [*ELSEWHERE, "..///server/share/x.py"])
def test_a_pasted_place_of_another_computer_is_not_looked_at(tmp_path, looked, path):
    for text in (f"{path}:3", f'File "{path}", line 3, in f', f"{path}(3,1): error C1: x"):
        place = place_of(text)
        rows = go_to_place.rows(_Window(tmp_path), text, place) if place else []
        assert [label for label, _go in rows if "server" in label or "pipe" in label] == []
    assert _elsewhere(looked) == []


@pytest.mark.parametrize("path", ELSEWHERE)
def test_a_programs_output_makes_no_link_to_another_computer(tmp_path, looked, path):
    for text in (f"{path}:3: error: x", f"{path}(3,1): error C1: x", f'File "{path}", line 3, in f', f"{path}:3: x"):
        assert not [link for link in find_links(text, [tmp_path], tmp_path) if "server" in link[2]]
    assert _plain_file(path, tmp_path) is None
    assert _elsewhere(looked) == []


@pytest.mark.parametrize("url", ["file:////server/share/x.py", "file:///%5C%5Cserver%5Cshare%5Cx.py", "file://server/share/x.py"])
def test_a_file_link_to_another_computer_is_not_looked_at(tmp_path, looked, url):
    assert file_url_target(url, tmp_path) is None
    assert _elsewhere(looked) == []


@pytest.mark.parametrize("path", ELSEWHERE)
def test_a_compilers_source_on_another_computer_is_not_read(tmp_path, looked, path):
    assert CompiledSources(tmp_path).column(path, 0, 4, []) == 4
    assert _elsewhere(looked) == []


@pytest.mark.parametrize("path", ELSEWHERE)
def test_a_ci_log_asks_for_no_file_of_another_computer(tmp_path, path):
    asked = []
    lines = [f"{path}:3: ValueError: x", f"{path}:3:1: error: x", f"{path}(3,1): error C1: x"]
    ci_log.diagnostics("job", lines, lambda file: asked.append(file) or False, CompiledSources(tmp_path))
    assert [file for file in asked if file.startswith("/")] == []


def test_a_place_of_this_computer_still_opens(tmp_path):
    library = tmp_path / "lib.py"
    library.write_text("a = 1\n")
    rows = go_to_place.rows(_Window(tmp_path / "project"), "", Place(library.as_posix(), 0, 0))
    assert rows[0][0] == f"{library.as_posix()}:1"
