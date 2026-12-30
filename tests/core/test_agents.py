import os
import os
import pathlib
import subprocess
import sys

import pytest

from candide.core import agents
from candide.core.agents import AgentMissing, install_agent, load_agents, logged_in, resolve_command
from candide.core.tools import InstallError, tools_dir


def _result(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def test_bundled_agents():
    names = [a.name for a in load_agents()]
    assert names == ["claude", "opencode", "vibe"]
    claude = next(a for a in load_agents() if a.name == "claude")
    assert claude.npm == "@agentclientprotocol/claude-agent-acp@0.118.1" and claude.system_prompt


def test_missing_agent_names_what_to_install():
    opencode = next(a for a in load_agents() if a.name == "opencode")
    missing = resolve_command(opencode, which=lambda _: None)
    assert isinstance(missing, AgentMissing) and "opencode" in missing


def test_npm_agent_resolves_to_node_and_the_installed_bin(tmp_path, monkeypatch):
    claude = next(a for a in load_agents() if a.name == "claude")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        bin_path = tools_dir() / "npm" / "node_modules" / ".bin" / "claude-agent-acp"
        bin_path.parent.mkdir(parents=True, exist_ok=True)
        bin_path.write_text(f"#!{sys.executable}\n")
        if os.name != "nt":
            bin_path.chmod(0o755)
        package = tools_dir() / "npm" / "node_modules" / "@agentclientprotocol" / "claude-agent-acp"
        package.mkdir(parents=True, exist_ok=True)
        (package / "package.json").write_text('{"bin": {"claude-agent-acp": "dist/index.js"}}')
        # npm's own entries in .bin are scripts for cmd.exe on Windows: the package's file is what node runs there.
        (package / "dist").mkdir(exist_ok=True)
        (package / "dist" / "index.js").write_text("")
        return _result()

    install_agent(claude, run=fake_run)

    assert any("install" in call for call in calls)
    resolved = resolve_command(claude, which=lambda _: None)
    assert not isinstance(resolved, AgentMissing)
    assert len(resolved) == 2
    if os.name == "nt":
        assert resolved[0].lower().endswith("node.exe")
        assert resolved[1].endswith(str(pathlib.Path("claude-agent-acp") / "dist" / "index.js"))
    else:
        assert pathlib.Path(resolved[0]).name.startswith("node")
        assert resolved[1] == str(tools_dir() / "npm" / "node_modules" / ".bin" / "claude-agent-acp")


def test_npm_agent_not_installed_is_missing():
    claude = next(a for a in load_agents() if a.name == "claude")
    assert isinstance(resolve_command(claude), AgentMissing)   # a fresh data folder from conftest


def test_install_agent_failure_raises_install_error():
    claude = next(a for a in load_agents() if a.name == "claude")

    with pytest.raises(InstallError):
        install_agent(
            claude,
            run=lambda argv, **kwargs: _result(1, stderr="npm ERR! 404 Not Found\n"),
        )


def test_install_agent_os_error_becomes_install_error():
    claude = next(a for a in load_agents() if a.name == "claude")

    def broken_run(argv, **kwargs):
        raise FileNotFoundError("node")

    with pytest.raises(InstallError):
        install_agent(claude, run=broken_run)


@pytest.mark.parametrize("more, why", [('command = ["bad"]\nbogus = true\n', "unknown keys: bogus"), ("", "missing keys: command")])
def test_an_agent_file_that_is_wrong_says_why(tmp_path, monkeypatch, more, why):
    monkeypatch.setenv("CANDIDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "bad.toml").write_text(f'title = "Bad"\n{more}')

    specs, wrong = agents.read_agents()
    assert wrong == [("agents/bad.toml", why)] and "claude" in [spec.name for spec in specs]


def test_a_missing_vibe_says_how_to_install_it():
    vibe = next(a for a in load_agents() if a.name == "vibe")
    missing = resolve_command(vibe, which=lambda _: None)
    assert isinstance(missing, AgentMissing) and "uv tool install --python 3.13 mistral-vibe" in missing


def test_a_program_uv_installed_is_found_off_the_path(tmp_path, monkeypatch):
    from conftest import write_program

    (tmp_path / "empty").mkdir()
    program = write_program(tmp_path, "vibe-acp", "pass\n")
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("UV_TOOL_BIN_DIR", str(tmp_path))
    vibe = next(a for a in load_agents() if a.name == "vibe")
    [found] = resolve_command(vibe)
    assert os.path.normcase(found) == os.path.normcase(str(program))


@pytest.fixture
def nobody(tmp_path, monkeypatch):
    """A home without any login."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for spec in load_agents():
        for name in (*spec.login_variables, "CLAUDE_CONFIG_DIR", "XDG_DATA_HOME", "VIBE_HOME"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(agents, "find_program", lambda name, outside: None)
    return tmp_path


def _agent_named(name):
    return next(spec for spec in load_agents() if spec.name == name)


def test_a_kept_login_is_seen_and_its_absence_is_not_a_no(nobody, monkeypatch):
    opencode = _agent_named("opencode")
    kept = nobody / ".local" / "share" / "opencode" / "auth.json"
    kept.parent.mkdir(parents=True)
    assert logged_in(opencode, nobody / "p") is None
    kept.write_text("{}\r\n", newline="")  # logged out, on Windows
    assert logged_in(opencode, nobody / "p") is None
    kept.write_text('{"a": "secret"}')
    assert logged_in(opencode, nobody / "p") is True
    monkeypatch.setenv("XDG_DATA_HOME", str(nobody / "elsewhere"))  # the other is not read then
    assert logged_in(opencode, nobody / "p") is None


def test_an_agents_own_command_says_whether_it_is_logged_in(nobody, monkeypatch):
    monkeypatch.setattr(agents, "find_program", lambda name, outside: outside == [nobody / "p"] and f"/bin/{name}")
    asked = []

    def ends_with(code):
        return lambda argv, **how: asked.append((argv, how["cwd"])) or _result(code)

    assert logged_in(_agent_named("claude"), nobody / "p", run=ends_with(0)) is True
    assert logged_in(_agent_named("claude"), nobody / "p", run=ends_with(1)) is False
    assert asked[0] == (["/bin/claude", "auth", "status"], nobody)

    def hangs(argv, **how):
        raise subprocess.TimeoutExpired(argv, 1)

    assert logged_in(_agent_named("claude"), nobody / "p", run=hangs) is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert logged_in(_agent_named("claude"), nobody / "p", run=ends_with(1)) is True


@pytest.fixture
def adapter_of(nobody, monkeypatch):
    """The Claude adapter installed, its own Claude Code of version `ours`; the user's `claude` says `theirs`."""
    monkeypatch.delenv("CLAUDE_CODE_EXECUTABLE", raising=False)
    agents._version_said.cache_clear()

    def install(ours):
        sdk = tools_dir() / "npm" / "node_modules" / "@anthropic-ai" / "claude-agent-sdk"
        sdk.mkdir(parents=True, exist_ok=True)
        (sdk / "package.json").write_text(f'{{"claudeCodeVersion": "{ours}"}}')

    return install


def _says(version, asked=None):
    def run(argv, **how):
        if asked is not None:
            asked.append((argv, how["cwd"]))
        return _result(0, f"{version} (Claude Code)\n")

    return run


def _users_claude(nobody, monkeypatch):
    program = nobody / "bin" / "claude"
    program.parent.mkdir()
    program.write_text("")
    monkeypatch.setattr(agents, "find_program", lambda name, outside: outside == [nobody / "p"] and name == "claude" and str(program))
    return str(program)


def test_the_users_claude_code_runs_when_it_is_newer_than_the_adapters(adapter_of, nobody, monkeypatch):
    adapter_of("2.1.347")
    program = _users_claude(nobody, monkeypatch)
    asked = []

    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says("2.1.358", asked)) == {"CLAUDE_CODE_EXECUTABLE": program}
    assert asked == [([program, "--version"], nobody)]  # not from the project's folder, whose settings it would read


@pytest.mark.parametrize("ours, theirs", [("2.1", "2.1.0"), ("2.1.0", "2.1")])
def test_the_same_version_written_shorter_is_not_newer(adapter_of, nobody, monkeypatch, ours, theirs):
    adapter_of(ours)
    _users_claude(nobody, monkeypatch)

    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says(theirs)) == {}


@pytest.mark.parametrize("theirs", ["2.1.347", "2.1.99", "2.0.400", "not a version"])
def test_the_adapters_own_claude_code_runs_when_the_users_is_not_newer(adapter_of, nobody, monkeypatch, theirs):
    adapter_of("2.1.347")
    _users_claude(nobody, monkeypatch)

    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says(theirs)) == {}


def test_nothing_is_asked_without_the_adapters_version_nor_when_the_user_names_one(adapter_of, nobody, monkeypatch):
    _users_claude(nobody, monkeypatch)
    asked = []
    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says("9.9.9", asked)) == {}
    adapter_of("2.1.347")
    monkeypatch.setenv("CLAUDE_CODE_EXECUTABLE", "/their/own/claude")
    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says("9.9.9", asked)) == {}
    assert asked == []


def test_without_a_claude_of_the_user_the_adapters_runs(adapter_of, nobody):
    adapter_of("2.1.347")
    assert agents.cli_environment(_agent_named("claude"), [nobody / "p"], _says("9.9.9")) == {}
