import pytest

from candide.core import debug_adapters, rustup
from candide.core.languages import Debugger


@pytest.fixture
def rustc(tmp_path, monkeypatch):
    program = tmp_path / "tool chain/bin/rustc"
    program.parent.mkdir(parents=True)
    program.touch()
    monkeypatch.setattr("shutil.which", lambda name: str(program) if name == "rustc" else None)
    return tmp_path / "tool chain/lib/rustlib/etc"


def test_what_shows_the_types_of_rust_comes_with_rustc(rustc):
    assert rustup.lldb_views() == []
    rustc.mkdir(parents=True)
    (rustc / "lldb_lookup.py").touch()
    assert rustup.lldb_views() == [f'command script import "{rustc / "lldb_lookup.py"}"']
    (rustc / "lldb_commands").touch()
    assert rustup.lldb_views()[1] == f'command source -s true "{rustc / "lldb_commands"}"'


def test_a_debugger_of_rust_is_told_of_it_and_another_is_not(rustc):
    rustc.mkdir(parents=True)
    (rustc / "lldb_lookup.py").touch()
    launch = {"program": "a", "initCommands": ["own"]}
    of_rust = debug_adapters.with_views(Debugger("lldb-dap", ["lldb-dap"], {}, views="rustc"), launch)
    assert of_rust == {"program": "a", "initCommands": [f'command script import "{rustc / "lldb_lookup.py"}"', "own"]}
    assert debug_adapters.with_views(Debugger("lldb-dap", ["lldb-dap"], {}), launch) is launch
    assert launch["initCommands"] == ["own"]
