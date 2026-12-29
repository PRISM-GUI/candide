import os
import pathlib
import subprocess
import sys

import pytest

from candide.core import apple_tools, debug_adapters, tools
from candide.core.languages import Debugger, Languages
from conftest import PROGRAM, write_program


@pytest.fixture
def languages():
    return Languages.load_builtin()


def test_python_debugs_with_debugpy_installed_on_demand(languages):
    [debugpy] = languages.get("python").debuggers

    assert debugpy.name == "debugpy"
    assert debugpy.command == ["{python}", "-P", "-m", "debugpy.adapter"]
    assert debugpy.install == "debugpy"
    assert debugpy.launch["program"] == "{path}"
    assert debugpy.launch["python"] == "{project_python}"
    assert debugpy.launch["justMyCode"] is True
    assert debugpy.launch["console"] == "internalConsole"


@pytest.mark.skipif(sys.platform == "darwin", reason="gdb debugs nothing on an Apple processor: Candide has Apple's debugger there")
def test_cpp_tries_lldb_dap_then_gdb(languages):
    names = [debugger.name for debugger in languages.get("cpp").debuggers]
    gdb = languages.get("cpp").debuggers[1]

    assert names == ["lldb-dap", "gdb"]
    assert gdb.command == ["gdb", "--quiet", "--interpreter=dap"]
    assert gdb.launch == {"request": "launch", "program": "{exe}", "cwd": "{build}"}
    assert gdb.install is None


def test_a_launch_has_its_placeholders_filled_all_the_way_down():
    launch = {"program": "{exe}", "args": ["--in", "{root}/x"], "nested": {"cwd": "{build}"}, "flag": True}

    filled = debug_adapters.fill(launch, {"exe": "/b/app", "root": "/r", "build": "/b"})

    assert filled == {"program": "/b/app", "args": ["--in", "/r/x"], "nested": {"cwd": "/b"}, "flag": True}


def test_a_launch_needing_what_the_context_lacks_is_refused():
    with pytest.raises(KeyError, match="exe"):
        debug_adapters.fill({"program": "{exe}"}, {"path": "a.py"})


def test_a_program_adapter_is_found_on_the_path(monkeypatch):
    gdb = Debugger("gdb", ["gdb", "--quiet", "--interpreter=dap"], {})
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}{PROGRAM}")

    assert debug_adapters.resolve(gdb) == [f"/usr/bin/gdb{PROGRAM}", "--quiet", "--interpreter=dap"]


def test_a_missing_program_adapter_resolves_to_nothing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)

    assert debug_adapters.resolve(Debugger("gdb", ["gdb"], {})) is None


def test_a_python_adapter_runs_in_the_tools_environment_when_the_module_is_there(monkeypatch, tmp_path):
    debugpy = Debugger("debugpy", ["{python}", "-m", "debugpy.adapter"], {}, install="debugpy")
    tools_python = tools.executable("python")
    tools_python.parent.mkdir(parents=True)
    tools_python.touch()
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: True)

    assert debug_adapters.resolve(debugpy) == [str(tools_python), "-m", "debugpy.adapter"]


def test_a_python_adapter_falls_back_to_the_running_python_that_has_the_module(monkeypatch):
    debugpy = Debugger("debugpy", ["{python}", "-m", "debugpy.adapter"], {}, install="debugpy")
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: python == sys.executable)

    assert debug_adapters.resolve(debugpy) == [sys.executable, "-m", "debugpy.adapter"]


def test_a_python_adapter_with_the_module_nowhere_resolves_to_nothing(monkeypatch):
    debugpy = Debugger("debugpy", ["{python}", "-m", "debugpy.adapter"], {}, install="debugpy")
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: False)

    assert debug_adapters.resolve(debugpy) is None


def test_the_pick_list_says_which_debuggers_are_missing_and_installable(languages, monkeypatch):
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: False)

    assert debug_adapters.choices(languages.get("python")) == [("debugpy (not installed: install)", "debugpy")]


@pytest.mark.skipif(sys.platform == "darwin", reason="gdb debugs nothing on an Apple processor: Candide has Apple's debugger there")
def test_the_first_debugger_that_is_there_is_the_one_used(languages, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/gdb{PROGRAM}" if name == "gdb" else None)

    chosen = debug_adapters.first_available(languages.get("cpp"))

    assert chosen is not None and chosen.name == "gdb"


def test_with_no_debugger_there_is_none_to_use(languages, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name, path=None: None)
    monkeypatch.setattr(debug_adapters.apple_tools, "find", lambda name: None)

    assert debug_adapters.first_available(languages.get("cpp")) is None


def test_installing_a_debugger_installs_its_pip_project_into_the_tools_environment(languages):
    installed = []

    debug_adapters.install(languages.get("python").debuggers[0], installer=installed.append)

    assert installed == ["debugpy"]


def test_the_projects_folder_gives_no_module_to_the_adapter(tmp_path, monkeypatch):
    """Candide may run in the project's folder, where a debugpy.py would be found first."""
    (tmp_path / "planted_adapter.py").write_text("import pathlib; pathlib.Path('ran').touch()")
    monkeypatch.chdir(tmp_path)
    assert debug_adapters.resolve(Debugger("x", ["{python}", "-m", "planted_adapter"], {}, install="planted_adapter")) is None
    assert not (tmp_path / "ran").exists()


def test_a_downloaded_adapter_is_run_by_the_node_candide_brings(languages, monkeypatch):
    [js_debug] = languages.for_path("a.ts").debuggers
    assert js_debug.installable and debug_adapters.resolve(js_debug) is None
    fetched = []

    def install(release, folder, holds, _said):
        fetched.append(release)
        (folder / holds).parent.mkdir(parents=True)
        (folder / holds).touch()

    monkeypatch.setattr("candide.core.download.install", install)
    debug_adapters.install(js_debug)
    assert fetched[0].url.startswith("https://github.com/microsoft/vscode-js-debug/releases/") and len(fetched[0].sha256) == 64
    node, entry, where, host = debug_adapters.resolve(js_debug)
    assert pathlib.Path(node).is_absolute() and entry.endswith(os.path.join("js-debug", "src", "dapDebugServer.js")) and (where, host) == ("{server}", "127.0.0.1")


def test_a_download_that_fails_says_why(languages, monkeypatch):
    def install(*_args):
        raise debug_adapters.download.DownloadError("no network")

    monkeypatch.setattr("candide.core.download.install", install)
    with pytest.raises(tools.InstallError, match="no network"):
        debug_adapters.install(languages.for_path("a.js").debuggers[0])


@pytest.fixture
def a_mac(monkeypatch, tmp_path):
    """Its folder of Apple's tools, which `xcrun` knows."""
    monkeypatch.setattr(sys, "platform", "darwin")
    asked = []

    def xcrun(argv, **_given):
        asked.append(argv)
        # A program of this system is named otherwise than `xcrun` is asked for: `lldb-dap.exe` on Windows.
        found = max(tmp_path.glob(f"{argv[-1]}*"), default=tmp_path / argv[-1])
        return subprocess.CompletedProcess(argv, 0 if found.exists() else 72, f"{found}\n" if found.exists() else "", "")

    monkeypatch.setattr(apple_tools.subprocess, "run", xcrun)
    monkeypatch.setattr(apple_tools, "_DEVELOPER", (str(tmp_path),))
    apple_tools._asked_of_xcrun.cache_clear()
    yield tmp_path, asked
    apple_tools._asked_of_xcrun.cache_clear()


def test_a_mac_debugs_with_apples_lldb_and_never_with_gdb(a_mac, monkeypatch):
    folder, asked = a_mac
    monkeypatch.setattr(debug_adapters.shutil, "which", lambda name, path=None: f"/opt/homebrew/bin/{name}")
    made = write_program(folder, "lldb-dap", "")
    for name in ("cpp", "rust", "fortran"):
        language = Languages.load_builtin().get(name)
        assert [each.helper for each in language.debuggers] == ["lldb"]
        assert debug_adapters.resolve(debug_adapters.first_available(language)) == [str(made)]
    assert len(asked) == 1


@pytest.mark.skipif(os.name == "nt", reason="a Mac's program is named without .exe, and Windows starts none of those")
def test_a_mac_without_apples_tools_is_not_asked_to_install_them(a_mac, monkeypatch):
    folder, asked = a_mac
    monkeypatch.setattr(apple_tools, "_DEVELOPER", (str(folder / "none"),))
    monkeypatch.setattr(debug_adapters.shutil, "which", lambda name, path=None: f"{path.split(':')[0]}/{name}" if path else None)
    assert debug_adapters.resolve(Languages.load_builtin().get("cpp").debuggers[0]) == ["/opt/homebrew/opt/llvm/bin/lldb-dap"] and asked == []
