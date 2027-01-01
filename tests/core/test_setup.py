import pathlib
import sys

import pytest

from candide.core import setup
from candide.core.agents import AgentSpec
from candide.core.languages import Debugger, Language, Server


@pytest.fixture
def machine(monkeypatch):
    """A Linux with dnf, and the programs put in the set; none of this machine's is looked at."""
    there = {"dnf"}
    monkeypatch.setattr(setup.sys, "platform", "linux")
    monkeypatch.setattr(setup.shutil, "which", lambda name, path=None: f"/bin/{name}" if name in there else None)
    monkeypatch.setattr(setup, "uv_program", lambda: "/bin/uv" if "uv" in there else None)
    monkeypatch.setattr(setup, "load_agents", list)
    monkeypatch.setattr(setup, "_runs", lambda argv: " ".join(argv) in there)
    monkeypatch.setattr(setup.server_choice, "installed", lambda server: server.name in there)
    monkeypatch.setattr(setup.debug_adapters, "first_available", lambda language: None)
    return there


CPP = Language("cpp", ["*.cpp"], "cpp", "C++", [Server("clangd", ["clangd"], install="clangd")])


def _found(languages=(), build=None, python=False, on_github=False, **more):
    return {check.title: check for check in setup.checks(list(languages), build=build, python=python, on_github=on_github, **more)}


def test_only_what_the_project_uses_is_looked_for(machine):
    assert list(_found()) == ["Git"]
    assert set(_found([CPP], "cmake", True, True)) == {
        "Git", "CMake", "C++ compiler", "C++ debugger", "C++ language server", "uv", "GitHub",
    }
    assert "CMake" not in _found([CPP], "meson")


def test_what_is_missing_comes_first_with_its_command(machine):
    machine |= {"git", "clangd"}
    found = _found([CPP], "cmake")
    assert list(found) == ["CMake", "C++ compiler", "C++ debugger", "Git", "C++ language server"]  # there: as they are asked
    assert found["CMake"].needed and found["CMake"].fix == setup.Typed("sudo dnf install cmake")
    assert found["C++ compiler"].fix == setup.Typed("sudo dnf install gcc-c++")
    assert not found["Git"].missing and not found["C++ debugger"].needed


def test_a_debugger_is_installed_by_candide(machine, monkeypatch):
    debugger = Debugger("debugpy", ["{python}"], {}, install="debugpy")
    python = Language("python", ["*.py"], "python", "Python", [], debuggers=[debugger])
    check = _found([python])["Python debugger"]
    assert check.fix == setup.DebuggerInstall("python", "debugpy") and not check.needed
    monkeypatch.setattr(setup.debug_adapters, "first_available", lambda language: debugger)
    assert not _found([python])["Python debugger"].missing


def test_how_to_get_a_tool_in_words():
    assert setup.how(setup.Typed("brew install gh")) == "brew install gh"
    assert setup.how(setup.ServerInstall("cpp", "clangd")) == (
        'call language.install_server(language="cpp", server="clangd"), which asks the user; they can do it in File > Set Up Tools'
    )
    assert setup.how(setup.FpgaTools()).startswith("call fpga.install_tools(), ")
    assert setup.how(None) == ""


def test_a_server_is_installed_by_candide(machine):
    assert _found([CPP])["C++ language server"].fix == setup.ServerInstall("cpp", "clangd")


def test_github_missing_then_logged_out_then_there(machine):
    assert _found(on_github=True)["GitHub"].fix == setup.Typed("sudo dnf install gh")
    machine.add("gh")
    assert _found(on_github=True)["GitHub"].fix == setup.Typed("gh auth login")
    machine.add("gh auth status")
    assert not _found(on_github=True)["GitHub"].missing


def test_without_a_known_package_the_page_is_opened(machine):
    assert setup.install("uv", "apt") == setup.Page("https://docs.astral.sh/uv/getting-started/installation/")
    assert isinstance(setup.install("cmake", None), setup.Page)
    assert set(setup._PACKAGES) == set(setup._PAGES)


def test_on_a_mac_xcode_brings_the_compiler(machine, monkeypatch):
    monkeypatch.setattr(setup.sys, "platform", "darwin")
    machine |= {"brew", "c++"}
    check = _found([CPP], "cmake")["C++ compiler"]
    assert check.missing and check.fix == setup.Typed("xcode-select --install")
    machine.add("xcode-select -p")
    assert not _found([CPP], "cmake")["C++ compiler"].missing


def test_on_windows_visual_studio_is_asked_for_its_compiler(machine, monkeypatch):
    asked = []
    monkeypatch.setattr(setup.sys, "platform", "win32")
    monkeypatch.setattr(setup, "_output", lambda argv: asked.append(argv) or "")
    machine.add("winget")
    check = _found([CPP], "cmake")["C++ compiler"]
    assert check.missing and check.needed and asked[0][0].endswith("vswhere.exe")
    assert check.fix.command.startswith("winget install --exact --id Microsoft.VisualStudio.2022.BuildTools --override ")
    monkeypatch.setattr(setup, "_output", lambda argv: r"C:\VS")
    assert _found([CPP], "cmake")["C++ compiler"].found == r"C:\VS"


@pytest.mark.parametrize("known, missing, note, then", [
    (True, False, "logged in", None),
    (None, False, "cannot tell whether it is logged in", setup.Typed("vibe --setup")),
    (False, True, "", None),
])
def test_an_agent_says_whether_it_is_logged_in(machine, monkeypatch, known, missing, note, then):
    vibe = AgentSpec("vibe", "Vibe", ("vibe-acp",), install="run `uv tool install vibe`", login="vibe --setup")
    monkeypatch.setattr(setup, "load_agents", lambda: [vibe])
    monkeypatch.setattr(setup, "resolve_command", lambda spec, outside: ["/bin/vibe-acp"])
    monkeypatch.setattr(setup, "logged_in", lambda spec, project: known)
    check = _found(project=pathlib.Path("/p"), trusted=True)["Vibe"]
    assert (check.missing, check.note, check.then) == (missing, note, then)
    if missing:
        assert (check.problem, check.fix) == ("not logged in", setup.Typed("vibe --setup"))
    assert setup.agents()[0].note == ""  # the start window does not wait for that


def test_an_agent_is_not_asked_about_its_login_in_a_folder_not_trusted(machine, monkeypatch):
    monkeypatch.setattr(setup, "load_agents", lambda: [AgentSpec("vibe", "Vibe", ("vibe-acp",), login="vibe --setup")])
    monkeypatch.setattr(setup, "resolve_command", lambda spec, outside: ["/bin/vibe-acp"])
    monkeypatch.setattr(setup, "logged_in", lambda *_args: pytest.fail("asked"))
    assert _found(project=pathlib.Path("/p"))["Vibe"].note == "cannot tell whether it is logged in"


def test_an_agent_candide_installs_through_npm_is_ticked_once_its_adapter_is_there(machine, monkeypatch):
    """Its adapter runs on Candide's own node: `claude` need not be on the computer, and until the adapter is
    installed there is nothing to tick."""
    claude = AgentSpec("claude", "Claude Code", ("{npm-bin}", "claude-agent-acp"), npm="@agentclientprotocol/claude-agent-acp@1")
    monkeypatch.setattr(setup, "load_agents", lambda: [claude])
    monkeypatch.setattr(setup, "logged_in", lambda spec, project: None)
    told = iter([setup.AgentMissing("claude is not installed"), ["/bin/node", "/t/npm/.bin/claude-agent-acp"]])
    monkeypatch.setattr(setup, "resolve_command", lambda spec, outside: next(told))
    missing = _found(project=pathlib.Path("/p"), trusted=True)["Claude Code"]
    assert missing.missing and "@agentclientprotocol/claude-agent-acp@1" in missing.problem
    assert missing.note == ""  # no login is asked of what is not there
    there = _found(project=pathlib.Path("/p"), trusted=True)["Claude Code"]
    assert not there.missing and there.found == "/t/npm/.bin/claude-agent-acp"
    assert there.note == "cannot tell whether it is logged in"


@pytest.mark.skipif(sys.platform == "win32", reason="its PATH is whole")
def test_a_short_path_gets_the_usual_folders_at_its_end(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".local" / "bin").mkdir(parents=True)
    environment = {"PATH": "/usr/bin"}
    setup.complete_path(environment)
    folders = environment["PATH"].split(":")
    assert folders[0] == "/usr/bin" and str(tmp_path / ".local/bin") in folders and str(tmp_path / ".cargo/bin") not in folders
    before = environment["PATH"]
    setup.complete_path(environment)
    assert environment["PATH"] == before


def test_on_windows_a_program_is_not_looked_for_in_the_folder_candide_was_started_from():
    environment = {"PATH": "C:\\Windows"}
    setup.complete_path(environment, windows=True)
    assert environment == {"PATH": "C:\\Windows", "NoDefaultCurrentDirectoryInExePath": "1"}


def test_a_server_candide_does_not_install_says_how_to_get_it(machine):
    rust = Server("rust-analyzer", ["rust-analyzer"], get="rustup component add rust-analyzer")
    assert setup.server_fix("rust", rust) == setup.Typed("sudo dnf install rust-analyzer")
    machine.add("rustup")
    assert setup.server_fix("rust", rust) == setup.Typed("rustup component add rust-analyzer")
    assert setup.server_fix("latex", Server("texlab", ["texlab"], get="https://x.org")) == setup.Page("https://x.org")
    assert setup.server_fix("a", Server("a", ["a"], npm=["a"])) == setup.ServerInstall("a", "a")


def test_a_language_with_a_few_files_only_is_offered_not_asked_for(machine):
    fortran = Language("fortran", ["*.f90"], display="Fortran", servers=[Server("fortls", ["fortls"], install="fortls")])
    found = _found([CPP, fortran], "meson", few={"fortran"})
    assert found["C++ language server"].needed and not found["Fortran language server"].needed
    assert found["Fortran compiler"].fix == setup.Typed("sudo dnf install gcc-gfortran")


def test_a_cargo_project_needs_cargo(machine):
    assert not _found(build="go")["C compiler"].needed and "C compiler" not in _found(build="meson")
    assert _found(build="cargo")["Cargo"].needed and "Cargo" not in _found(build="meson")


def test_miri_is_offered_where_rustup_can_install_it(machine, monkeypatch, tmp_path):
    monkeypatch.setattr(setup, "find", lambda name, **_how: f"/bin/{name}" if name == "cargo" else None)
    monkeypatch.setattr(setup.rustup, "beside", lambda _program: tmp_path / "rustup")
    assert "Miri" not in _found(build="cargo")  # a distribution's Rust has no nightly
    (tmp_path / "rustup").write_text("")
    asked = []
    monkeypatch.setattr(setup, "_output", lambda argv, **how: asked.append((argv[1:], how)) or "")
    miri = _found(build="cargo")["Miri"]
    assert miri.missing and not miri.needed and miri.fix.command.startswith("rustup toolchain install nightly")
    [how] = [how for argv, how in asked if "cargo-miri" in argv]
    assert how["at_home"] and how["env"]["RUSTUP_AUTO_INSTALL"] == "0"  # asking installs nothing


@pytest.mark.parametrize(("toolchain", "command"), [("toolchains/stable", "rustup component add rust-src"), ("usr", "sudo dnf install rust-src")])
def test_a_rust_without_its_sources_is_told(machine, monkeypatch, tmp_path, toolchain, command):
    sysroot, folders = tmp_path / toolchain, []

    def output(argv, at_home=False, folder=None, env=None):
        folders.append("home" if at_home else folder)
        return str(sysroot)

    monkeypatch.setattr(setup, "_output", output)
    monkeypatch.delenv("RUST_SRC_PATH", raising=False)
    rust = Language("rust", ["*.rs"], "rust", "Rust", [Server("rust-analyzer", ["rust-analyzer"])])
    check = _found([rust], "cargo", project=tmp_path, trusted=True)[setup.RUST_SOURCES]
    assert check.missing and not check.needed and check.fix == setup.Typed(command) and folders[-1] == tmp_path
    machine.add("rust-analyzer")
    assert _found([rust], "cargo", project=tmp_path)[setup.RUST_SOURCES].needed and folders[-1] == "home"
    (sysroot / "lib/rustlib/src/rust/library").mkdir(parents=True)
    assert not _found([rust], "cargo")[setup.RUST_SOURCES].missing


def test_what_fpga_work_takes_is_known_before_the_project_has_a_file_of_it(machine, tmp_path):
    asked = {check.title: check for check in setup.for_fpga(tmp_path)}
    assert {"Yosys", "nextpnr", "Icarus Verilog", "openFPGALoader"} <= set(asked) and asked["Yosys"].fix == setup.FpgaTools()
