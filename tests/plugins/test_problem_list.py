import contextlib

import pytest

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.plugins.problem_list import ProblemList

from plugins.test_fpga import new_core


def _fact(path, message, source="lsp:python"):
    at = Position(0, 0)
    return Fact("diagnostic", Location(path, Range(at, at)), source, None, message, data={"severity": "error"})


class _Server:
    def said_of(self, path, _seconds):
        return None if path == "slow.py" else [_fact(path, f"wrong in {path}")]


class _Files:
    def key(self, path):
        return path

    @contextlib.contextmanager
    def opened(self, _path, _seconds):
        yield


@pytest.fixture
def listed(tmp_path, monkeypatch):
    for name in ("a.py", "b.py", "slow.py", "notes.txt"):
        (tmp_path / name).write_text("")
    core = new_core(tmp_path)
    monkeypatch.setattr(core.code_model, "provider_of", lambda language: _Server() if language == "python" else None)
    ProblemList(core, _Files())
    core.facts.replace("build", "a.py", [_fact("a.py", "the build's", "build")])
    return lambda **how: core.commands.run("diagnostics.list", **how)


def test_what_nobody_read_is_said(listed):
    *rows, last = listed()
    assert [row["message"] for row in rows] == ["the build's"]
    assert last["not_read"] == 3 and "b.py" in last["message"] and "notes.txt" not in last["message"]


def test_a_file_that_is_not_open_is_read_when_it_is_asked_for(listed):
    assert [row["message"] for row in listed(path="a.py")] == ["the build's", "wrong in a.py"]
    assert listed(path="slow.py")[-1]["not_read"] == 1


def test_the_whole_project_is_read(listed):
    *rows, last = listed(check=True)
    assert [row["message"] for row in rows] == ["the build's", "wrong in a.py", "wrong in b.py"]
    assert (last["not_read"], "slow.py" in last["message"]) == (1, True)
