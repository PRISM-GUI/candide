"""The Agents panel: sessions with the fake ACP agent, in a headless window on a trusted git repo."""

import json
import os
import pathlib
import subprocess
import sys
import threading

import prism
import pytest

from candide.app import build_window
from candide.core.agents import AgentSpec
from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(60)

FAKE_AGENT = pathlib.Path(__file__).parent / "agents" / "fake_agent.py"
FAKE_SPEC = AgentSpec(name="fake", title="Fake", command=(sys.executable, str(FAKE_AGENT)))


def _git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.agents.sessions.load_agents", lambda: [FAKE_SPEC])
    monkeypatch.setattr("candide.ui.agents_window.load_agents", lambda: [FAKE_SPEC])
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "a.txt").write_text("one\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "first")
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    core.commands.command("demo.delete", mutating=True)(lambda path: None)
    window = build_window(core)
    yield window
    window.close()


def _on_logic_thread(window, app, call):
    done = threading.Event()

    def run():
        call()
        done.set()

    window._post(run)
    app.wait_until(done.is_set, 5)


def _start(window, app):
    window.ag_agent.value = "Fake"
    window.ag_place.value = "folder"
    _on_logic_thread(window, app, lambda: setattr(window.ag_start, "value", window.ag_start.value + 1))
    app.wait_until(lambda: window.ag_session.value is not None, 10)


def _send(window, app, text):
    _on_logic_thread(window, app, lambda: window._agents.submit(text))


def _rows(window):
    source = window.ag_cards_source
    return [source.label(index) for index in range(source.root_count())]


def _press(window, app, row, action):
    _on_logic_thread(window, app, lambda: window.ag_cards_source.run_action(row, action))


def _echoed(window, word):
    before_mcp = window.ag_transcript.text.split("mcp:")[0]
    return "echo:" in before_mcp and before_mcp.rstrip().endswith(word)


def _fake_processes(tmp_path):
    out = subprocess.run(["pgrep", "-f", str(FAKE_AGENT)], capture_output=True, text=True)
    return [line for line in out.stdout.split() if line]


def test_a_prompt_shows_the_echo_of_the_agent(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "hello")
        app.wait_until(lambda: _echoed(window, "hello"), 10)


def _click(window, app, button):
    _on_logic_thread(window, app, lambda: setattr(button, "value", button.value + 1))


def test_allow_button_answers_a_permission_ask_and_the_box_hides(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert window.ag_ask_text.value == "Edit a.txt"
        assert [window.ag_ask_0.text, window.ag_ask_1.text] == ["Allow once", "Reject once"]
        assert [window.ag_ask_show_0.value, window.ag_ask_show_1.value, window.ag_ask_show_2.value] == [True, True, False]
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: "chose: allow" in window.ag_transcript.text, 10)
        assert not window.ag_ask_has.value


def test_tool_call_rows_are_plain_text_with_an_icon(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        rows = _rows(window)
        assert any(row.startswith("Edit a.txt \u2014 ") for row in rows)
        assert not any("[" in row for row in rows)


def test_deny_on_an_approval_refuses_the_mcp_call(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        running = window.core.agents.running()[0]
        token = window.core.agents._tokens[running.id]
        from agents.test_sessions import _call, _text

        results = []
        caller = threading.Thread(
            target=lambda: results.append(_call(running.mcp_url, token, "demo.delete", {"path": "a.txt"})),
            daemon=True,
        )
        caller.start()
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert "demo.delete" in window.ag_ask_text.value
        assert [window.ag_ask_0.text, window.ag_ask_1.text] == ["Allow", "Deny"]
        _click(window, app, window.ag_ask_1)
        caller.join(10)
        assert [_text(result) for result in results] == ["refused by the user"]
        assert not window.ag_ask_has.value


def test_a_session_opened_elsewhere_is_selected_on_its_first_event(window):
    with prism.headless(window, timeout=20) as app:
        session_id = window.core.agents.open("fake", "folder", False)
        window.core.agents.get(session_id).session.prompt("hello")
        app.wait_until(lambda: window.ag_session.value is not None, 10)
        assert window.ag_session.value.startswith(f"{session_id}:")


def test_the_saved_layout_has_version_7_and_the_agents_panel(window):
    persist = window.core.persist_dir
    window.close()
    payload = json.loads((persist / "layout.json").read_text())
    assert payload["version"] == 7
    assert "agents" in json.dumps(payload["layout"])


def test_closing_the_window_leaves_no_fake_agent_process(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "hello")
        app.wait_until(lambda: _echoed(window, "hello"), 10)
        assert _fake_processes(tmp_path)
    window.close()
    assert _fake_processes(tmp_path) == []
