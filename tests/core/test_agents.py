import os
import pathlib
import subprocess
import sys

import pytest

from candide.core import agents
from candide.core.agents import AgentMissing, install_agent, load_agents, resolve_command
from candide.core.tools import InstallError, tools_dir


def _result(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def test_bundled_agents_are_claude_and_opencode():
    names = [a.name for a in load_agents()]
    assert names == ["claude", "opencode"]
    claude = next(a for a in load_agents() if a.name == "claude")
    assert claude.npm == "@agentclientprotocol/claude-agent-acp@0.118.1" and claude.system_prompt


def test_missing_agent_names_what_to_install():
    opencode = next(a for a in load_agents() if a.name == "opencode")
    missing = resolve_command(opencode, which=lambda _: None)
    assert isinstance(missing, AgentMissing) and "opencode" in missing


def test_npm_agent_resolves_to_node_and_the_installed_bin(tmp_path, monkeypatch):
    # after install_agent with a fake npm run that creates the bin script, resolve_command
    # returns [<node executable>, <tools_dir>/npm/node_modules/.bin/claude-agent-acp or its JS entry]
    claude = next(a for a in load_agents() if a.name == "claude")
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        bin_path = tools_dir() / "npm" / "node_modules" / ".bin" / "claude-agent-acp"
        bin_path.parent.mkdir(parents=True, exist_ok=True)
        bin_path.write_text(f"#!{sys.executable}\n")
        if os.name != "nt":
            bin_path.chmod(0o755)
        return _result()

    install_agent(claude, run=fake_run)

    assert any("install" in call for call in calls)
    resolved = resolve_command(claude, which=lambda _: None)
    assert not isinstance(resolved, AgentMissing)
    assert len(resolved) == 2
    if os.name == "nt":
        assert resolved[0].lower().endswith("node.exe")
        assert "claude-agent-acp" in resolved[1]
    else:
        assert pathlib.Path(resolved[0]).name.startswith("node")
        assert resolved[1] == str(tools_dir() / "npm" / "node_modules" / ".bin" / "claude-agent-acp")


def test_npm_agent_not_installed_is_missing():
    claude = next(a for a in load_agents() if a.name == "claude")
    assert isinstance(resolve_command(claude), AgentMissing)   # fresh XDG_DATA_HOME from conftest


def test_install_agent_failure_raises_install_error():
    claude = next(a for a in load_agents() if a.name == "claude")

    with pytest.raises(InstallError):
        install_agent(
            claude,
            run=lambda argv, **kwargs: _result(1, stderr="npm ERR! 404 Not Found\n"),
        )


def test_unknown_key_in_an_agent_file_is_an_error(tmp_path, monkeypatch):
    (tmp_path / "bad.toml").write_text(
        'name = "bad"\ntitle = "Bad"\ncommand = ["bad"]\nbogus = true\n'
    )
    monkeypatch.setattr(agents, "_BUNDLED", tmp_path)

    with pytest.raises(ValueError, match="bad.toml"):
        load_agents()
