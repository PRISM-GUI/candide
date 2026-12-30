"""A file alone that a compiler makes a program of, run and debugged: Fortran's and Rust's."""

import pathlib
import shutil
import sys

import pytest

from candide.core import debug_adapters
from candide.core.core import open_workspace
from candide.core.fortran_modules import compiled_with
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
# a Mac's gdb starts no program: Candide debugs native code with lldb-dap there (languages._is_gdb_on_a_mac)
NATIVE_DEBUGGER = "lldb-dap" if sys.platform == "darwin" else "gdb"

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


def test_the_files_a_fortran_file_needs():
    sources = {
        "main.f90": "program main\n  use, intrinsic :: iso_fortran_env\n  USE Shapes, only: x\nend program\n",
        "shapes.f90": "module shapes\n  use :: base ! first\n  interface\n    module subroutine draw()\n    end subroutine\n  end interface\nend module\n",
        "drawing.f90": "submodule (shapes) drawing\nend submodule\n", "base.f90": "module base\nend module base\n",
        "other.f90": "module other\nend module\n", "second.f90": "module shapes\nend module\nprogram second\nend program\n",
        "a.f90": "module a\nuse b\nend module\n", "b.f90": "module b\nuse a\nend module\n",
    }
    found = compiled_with("main.f90", sources)
    assert set(found) == {"base.f90", "shapes.f90", "drawing.f90", "main.f90"}
    assert found.index("base.f90") < found.index("shapes.f90") < min(found.index("main.f90"), found.index("drawing.f90"))
    assert compiled_with("base.f90", sources) == ["base.f90"] and set(compiled_with("a.f90", sources)) == {"a.f90", "b.f90"}


@needs_gfortran
def test_a_fortran_file_is_compiled_with_the_modules_of_its_folder(opened, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in/zed.f90").write_text("module zed\n  use base\ncontains\n  subroutine say()\n    print *, 'base is', number\n  end subroutine\nend module\n")
    (tmp_path / "in/base.f90").write_text("module base\n  integer, parameter :: number = 7\nend module\n")
    (tmp_path / "in/main.f90").write_text("program main\n  use zed\n  call say()\nend program\n")
    core = opened(tmp_path)
    assert core.commands.run("run.file", path="in/main.f90") == "exited with code 0"
    assert "base is" in _printed(core)
    (tmp_path / "in/base.f90").write_text("module base\n  integer, parameter :: number = nothing\nend module\n")
    assert "Not started" in core.commands.run("run.file", path="in/main.f90")
    assert "in/base.f90" in {fact["path"] for fact in core.facts.query("select path from facts where kind = 'diagnostic'")}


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
    assert debugger == NATIVE_DEBUGGER and program.is_file()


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
    assert core.commands.run("debug.target", target="app") is None and began[0][0] == NATIVE_DEBUGGER
