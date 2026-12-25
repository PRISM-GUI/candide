"""How long the functions are, as a language server tells."""

import os
import threading

import pytest

from candide.core.code_model import Symbol
from candide.core.location import Location, Position, Range
from candide.plugins import function_sizes
from candide.plugins.function_sizes import FunctionSizes
from test_symbol_graph_commands import FakeProvider, done, make


def _symbol(name, kind, first, last, container=""):
    at = Range(Position(first, 4), Position(first, 5))
    return Symbol(name, kind, Location("", at), container, Range(Position(first, 0), Position(last, 1)))


class Provider(FakeProvider):
    def __init__(self):
        super().__init__()
        self.read = []

    def document_symbols_async(self, path):
        self.read.append(path)
        name = path.removesuffix(".py")
        return done([_symbol("Class", "class", 0, 99), _symbol(name, "method", 2, 11, "Class"), _symbol("n", "variable", 1, 1)])


@pytest.fixture
def provider(tmp_path):
    (tmp_path / "small.py").write_text("x\n")
    (tmp_path / "large.py").write_text("x\n" * 50)
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "theirs.py").write_text("x\n")
    (tmp_path / "made").mkdir()
    (tmp_path / "made" / "a.py").write_text("x\n")
    (tmp_path / "read.me").write_text("x\n")
    return Provider()


class Git:
    def ignored(self):
        return ["made/"]


def _sizes(tmp_path, provider):
    core = make(tmp_path, provider)
    return core, FunctionSizes(core, core.symbol_graph, Git)


def test_several_files_are_read_at_once(tmp_path, provider):
    together, read = threading.Barrier(2, timeout=10), provider.document_symbols_async
    provider.document_symbols_async = lambda path: (together.wait(), read(path))[1]
    core, sizes = _sizes(tmp_path, provider)
    assert sizes.read() is False
    assert {row["name"] for row in core.facts.query("select name from function_sizes")} == {"large", "small"}


def test_the_largest_file_is_read_first_and_only_once(tmp_path, provider, monkeypatch):
    monkeypatch.setattr(function_sizes, "_AT_ONCE", 1)
    core, sizes = _sizes(tmp_path, provider)
    assert sizes.read() is False and provider.read == ["large.py", "small.py"]
    (first, _second) = core.facts.query("select * from function_sizes")
    assert first == {"path": "large.py", "line": 3, "name": "large", "lines": 10, "container": "Class"}
    sizes.read()
    assert len(provider.read) == 2
    os.utime(tmp_path / "small.py", ns=(1, 1))
    sizes.read()
    assert provider.read[2:] == ["small.py"]
    (tmp_path / "large.py").unlink()
    said = core.commands.run("facts.longest_functions")
    assert said["files_left"] == 0 and [f["name"] for f in said["functions"]] == ["small"]


def test_a_round_ends_and_the_next_one_reads_on(tmp_path, provider, monkeypatch):
    monkeypatch.setattr(function_sizes, "_AT_ONCE", 1)
    moments = iter(range(100))
    monkeypatch.setattr(function_sizes.time, "monotonic", lambda: next(moments) / 2)
    monkeypatch.setattr(function_sizes, "_ROUND_SECONDS", 0.6)
    _core, sizes = _sizes(tmp_path, provider)
    assert sizes.read() is True and provider.read == ["large.py"]
    assert sizes.read() is False and provider.read == ["large.py", "small.py"]


def test_a_language_without_a_server_is_let_go_until_there_is_one(tmp_path, provider):
    provider.ready = False
    core, sizes = _sizes(tmp_path, provider)
    assert sizes.read() is False and provider.read == []
    assert core.commands.run("facts.longest_functions") == {"files_left": 0, "functions": []}
    provider.ready = True  # it was installed meanwhile
    assert len(core.commands.run("facts.longest_functions")["functions"]) == 2


def test_a_server_that_chokes_on_a_file_goes_on_with_the_others(tmp_path, provider):
    provider.document_symbols_async = lambda path: done(error=ValueError("no")) if path == "large.py" else Provider.document_symbols_async(provider, path)
    core, sizes = _sizes(tmp_path, provider)
    assert sizes.read() is False
    assert [row["name"] for row in core.facts.query("select name from function_sizes")] == ["small"]


def test_nothing_is_read_once_the_project_closes(tmp_path, provider):
    _core, sizes = _sizes(tmp_path, provider)
    sizes.stop()
    assert sizes.read() is False and provider.read == []
