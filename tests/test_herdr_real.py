"""The Herdr panel with the real hc, in a session and folders of the test's own, never the user's."""

import os
import shutil
import subprocess
import tempfile
import time

import prism
import pytest

from candide.app import build_window
from candide.core import herdr
from candide.core.core import open_workspace

HC = shutil.which("hc") if shutil.which("herdr-core") else None
pytestmark = [
    pytest.mark.skipif(HC is None or os.name == "nt", reason="needs hc (herdr-core)"),
    pytest.mark.timeout(60),
]


@pytest.fixture
def scratch(monkeypatch):
    folder = tempfile.mkdtemp(prefix="hc", dir="/tmp")  # a socket's path has to be short
    for name in ("XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        os.makedirs(f"{folder}/{name[4]}", mode=0o700, exist_ok=True)
        monkeypatch.setenv(name, f"{folder}/{name[4]}")
    monkeypatch.delenv("HC_SOCKET", raising=False)
    monkeypatch.delenv("HC_TERMINAL_ID", raising=False)
    monkeypatch.setenv("HC_SESSION", "candide-test")
    monkeypatch.setattr(herdr, "program", lambda: HC)
    yield folder
    for session in ("candide-test", "candide-box"):
        env = {**os.environ, "HC_SESSION": session}
        for terminal in _live(env):
            subprocess.run([HC, "kill", terminal], env=env, capture_output=True)
        subprocess.run([HC, "server", "stop"], env=env, capture_output=True)
    shutil.rmtree(folder, ignore_errors=True)


def _live(env):
    import json

    said = subprocess.run([HC, "ls", "--json"], env=env, capture_output=True, text=True).stdout
    return [each["address"] for each in json.loads(said or "{}").get("terminals", []) if "/" not in each["address"]]


def _until(condition, seconds=15.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def test_the_core_is_not_started_by_looking(scratch):
    assert herdr.is_running() is False
    assert not os.path.exists(f"{scratch}/R/herdr-core/candide-test.sock")
    assert herdr.snapshot() == herdr.Snapshot()  # a call does start it
    assert herdr.is_running() is True


def test_a_refusal_says_why(scratch):
    with pytest.raises(herdr.HerdrError, match="t99"):
        herdr.call("terminal.kill", terminal="t99")


def test_a_terminal_starts_shows_its_status_opens_in_a_tab_and_outlives_the_window(scratch, tmp_path):
    window = build_window(open_workspace(tmp_path))
    program = "printf '\\033]7501;state=blocked:msg=bWF5IEk/\\033\\\\'; echo ready; read answer; echo got $answer; sleep 60"
    try:
        with prism.headless(window, timeout=40) as app:
            assert "herdr" in dict((name, title) for name, title, _ in window.core.panels.entries())
            window._post(lambda: window._herdr.ask_start(""))
            app.wait_until(lambda: window.hd_popup.open and window.hd_folder.value == str(tmp_path), 10)
            window._post(lambda: (setattr(window.hd_what, "value", "Shell"), setattr(window.hd_task, "value", program)))
            window._post(window._herdr._start)
            app.wait_until(lambda: window._herdr._last is not None and window._herdr._last.terminals, 15)
            if prism.has_terminal:
                app.wait_until(lambda: "Shell (t1)" in window._terminals._shells, 10)
                shown = window._terminals.terminal("Shell (t1)")
                app.wait_until(lambda: "ready" in shown.text, 15)
                assert window._terminals.busy_names() == []  # closing the tab ends nothing
            app.wait_until(lambda: window._herdr._last.terminals[0].status == "blocked", 10)
            (terminal,) = window._herdr._last.terminals
            assert terminal.message == "may I?"
            assert terminal.folder == str(tmp_path.resolve())
    finally:
        window.close()
    assert [each.address for each in herdr.snapshot().terminals] == ["t1"]
    assert "ready" in herdr.call("terminal.read", terminal="t1")["text"]


def test_a_terminal_on_another_machine(scratch, tmp_path):
    """`sh -c` stands for ssh; the other session, for the other machine."""
    subprocess.run(
        [HC, "machine", "add", "--name", "box", "--session", "candide-box", "--via", "sh -c"], check=True, capture_output=True, timeout=30
    )
    changes = []
    follower = herdr.Follower(changes.append)
    try:
        _until(lambda: changes and [(m.name, m.state) for m in changes[-1].machines] == [("box", "connected")])
        address = herdr.start(["sh", "-c", "sleep 60"], "box", str(tmp_path))
        assert address.startswith("box/")
        _until(lambda: changes[-1].terminals)
        (terminal,) = changes[-1].terminals
        assert (terminal.machine, terminal.folder) == ("box", str(tmp_path.resolve()))
        herdr.call("terminal.kill", terminal=address)
        _until(lambda: changes[-1].terminals == ())
    finally:
        follower.close()


_AGENT = "import sys\nprint('\\033]7501;state=%s\\033\\\\', flush=True)\nfor line in sys.stdin:\n    print('got', line, flush=True)\n"


def test_an_agent_gets_a_prompt_unless_it_asks_something(scratch, tmp_path):
    for state in ("idle", "blocked"):
        (tmp_path / state).mkdir()
        (tmp_path / state / "claude").write_text(_AGENT % state)
    idle, asks = (herdr.start(["python3", str(tmp_path / state / "claude")]) for state in ("idle", "blocked"))
    shell = herdr.start([])
    known = herdr.known_agents()
    # the status comes with the program's first output, what runs in front when Herdr next looks (later on a Mac)
    _until(lambda: {each.address: (each.status, each.is_agent(known)) for each in herdr.snapshot().terminals}
           == {idle: ("idle", True), asks: ("blocked", True), shell: ("", False)})
    herdr.prompt(idle, "repair it\nplease")
    _until(lambda: "got please" in herdr.call("terminal.read", terminal=idle)["text"])
    for address, why in ((asks, "waits for your answer"), (shell, "is not an agent")):
        with pytest.raises(herdr.HerdrError, match=why):
            herdr.prompt(address, "repair it")
        assert "repair" not in herdr.call("terminal.read", terminal=address)["text"]
