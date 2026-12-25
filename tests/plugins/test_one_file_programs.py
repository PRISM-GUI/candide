"""A file alone that a compiler makes a program of, run and debugged: Fortran's and Rust's."""

import pathlib
import shutil

import pytest

from candide.core import debug_adapters
from candide.core.core import open_workspace
from candide.plugins.debug import DebugPlugin
from tests.plugins.test_meson_build import needs_meson
from tests_helpers_cargo import needs_cargo

needs_gfortran = pytest.mark.skipif(shutil.which("gfortran") is None, reason="needs gfortran")

GOOD = """module shapes
contains
  integer function twice(n)
    integer, intent(in) :: n
    twice = 2 * n
  end function
end module

program main
  use shapes
  print *, "twice", twice(21)
end program
"""
BAD = "program main\n  implicit none\n  x = 1\nend program\n"


@pytest.fixture
def opened():
    cores = []

    def open_it(root):
        cores.append(open_workspace(root))
        return cores[-1]

    yield open_it
    for core in cores:
        core.close()


@pytest.fixture
def began(monkeypatch):
    """What would be debugged: a real debugger is not started."""
    began = []
    monkeypatch.setattr(debug_adapters, "resolve", lambda adapter: list(adapter.command))
    monkeypatch.setattr(DebugPlugin, "_begin", lambda self, adapter, launch, cwd, title, tab="": began.append((adapter.name, pathlib.Path(launch["program"]))))
    return began


def _printed(core):
    return "\n".join(core.output.last("run")[1])


@needs_gfortran
def test_a_fortran_file_runs_and_leaves_nothing_in_the_project(opened, tmp_path):
    (tmp_path / "a.f90").write_text(GOOD)
    core = opened(tmp_path)
    assert core.commands.run("run.file", path="a.f90") == "exited with code 0"
    assert "twice          42" in _printed(core)
    assert {path.name for path in tmp_path.iterdir()} - {".candide"} == {"a.f90"}
    core.commands.run("run.set_options", program="a.f90", arguments="x", folder="")
    assert core.commands.run("run.again") == "exited with code 0"


@needs_gfortran
def test_what_gfortran_refuses_is_a_problem_until_it_is_mended(opened, tmp_path):
    (tmp_path / "a.f90").write_text(BAD)
    core = opened(tmp_path)
    assert core.commands.run("run.file", path="a.f90") == "Not started: gfortran exited with code 1"
    [problem] = core.facts.of("a.f90", "diagnostic")
    assert (problem.location.range.start.line, problem.location.range.start.character, problem.data["severity"]) == (2, 2, "error")
    (tmp_path / "a.f90").write_text(GOOD)
    core.commands.run("run.file", path="a.f90")
    assert core.facts.of("a.f90", "diagnostic") == []


@needs_gfortran
def test_a_fortran_file_is_debugged(opened, tmp_path, began):
    (tmp_path / "a.f90").write_text(GOOD)
    assert opened(tmp_path).commands.run("debug.file", path="a.f90") is None
    [(debugger, program)] = began
    assert debugger == "gdb" and program.is_file()


@needs_cargo
def test_a_rust_file_alone_runs(opened, tmp_path):
    (tmp_path / "a.rs").write_text('fn main() { println!("hello"); }\n')
    core = opened(tmp_path)
    assert core.commands.run("run.file", path="a.rs") == "exited with code 0" and "hello" in _printed(core)


def test_a_compiler_that_is_missing_is_said(opened, tmp_path, monkeypatch):
    (tmp_path / "a.f90").write_text(GOOD)
    monkeypatch.setattr("candide.core.programs.find", lambda *_names, **_how: None)
    assert opened(tmp_path).commands.run("run.file", path="a.f90").startswith("gfortran is not installed")


@needs_gfortran
@needs_meson
@pytest.mark.timeout(180)
def test_a_meson_project_in_fortran(opened, tmp_path, began):
    (tmp_path / "meson.build").write_text("project('demo', 'fortran')\nexecutable('app', 'a.f90')\n")
    (tmp_path / "a.f90").write_text(BAD)
    core = opened(tmp_path)
    core.commands.run("meson.setup", name="build")
    assert core.commands.run("meson.build").errors == 1
    [problem] = core.facts.of("a.f90", "diagnostic")
    assert problem.location.range.start.line == 2
    assert "run a target" in core.commands.run("run.file", path="a.f90")
    (tmp_path / "a.f90").write_text(GOOD)
    assert core.commands.run("run.target", target="app") == "exited with code 0"
    assert core.commands.run("debug.target", target="app") is None and began[0][0] == "gdb"
