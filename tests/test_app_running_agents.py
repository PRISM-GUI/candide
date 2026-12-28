"""What the user asks for is given to an agent that runs already: a conversation of the Agents panel, or an agent in a
terminal of Herdr's, whose answers a function stands for."""

import prism
import pytest

from candide.agents.issue_prompt import Task
from candide.core import herdr
from candide.core.herdr import HerdrError, Snapshot, Terminal
from test_app_agent_tools import _select_line_two
from test_app_agents import _on_logic_thread, _start_session, window  # noqa: F401  (fixture)
from test_app_failures import _asked

pytestmark = pytest.mark.timeout(60)


def _agent(address, folder, status="idle", title="claude"):
    return Terminal(address, title, str(folder), status, program="node", argv=("node", "/usr/bin/claude"))


@pytest.fixture
def terminals(window, monkeypatch, tmp_path):  # noqa: F811
    """What Herdr has, and what it was asked: `said` answers a call."""
    calls, said = [], {"terminal.send": {"started": True, "turn": 1}, "templates.list": {}}
    shown = [_agent("t1", "/elsewhere/api"), _agent("box/t2", f"/srv/{tmp_path.name}", "working"), _agent("t3", tmp_path, "blocked"),
             Terminal("t4", "zsh", str(tmp_path), "done", program="zsh"), Terminal("t5", "top", str(tmp_path), program="top"),
             Terminal("t6", "gone", str(tmp_path), "idle"), Terminal("t7", "far", str(tmp_path), "idle", program="ssh"),
             Terminal("t8", "server", str(tmp_path), "idle", program="node", argv=("node", "server.js"))]

    def call(method, **params):
        if method != "templates.list":
            calls.append((method, params))
        answer = said.get(method)
        if isinstance(answer, Exception):
            raise answer
        if method == "terminal.get":
            it = next(each for each in shown if each.address == params["terminal"])
            return answer or {"address": it.address, "name": it.title, "status": {"state": it.status}, "foreground": {"name": it.program, "argv": it.argv, "cwd": it.folder}}
        return answer

    monkeypatch.setattr(herdr, "call", call)
    window._herdr._last = Snapshot((), tuple(shown))
    return calls, said


def _herdr_labels(window):  # noqa: F811
    return [label for label in window.ag_agent.options if "Herdr" in label]


def test_agents_of_herdr_that_can_take_it_are_offered_this_projects_first(window, terminals, tmp_path):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        assert _herdr_labels(window) == [f"claude in {tmp_path.name}, Herdr box/t2 (goes on)", "claude in api, Herdr t1 (goes on)"]
        assert window.ag_agent.value == "Fake" and window.ag_place_show.value and window.ag_start.text == "Start"
        window.ag_agent.value = _herdr_labels(window)[1]
        app.wait_until(lambda: window.ag_start.text == "Send", 5)
        assert not window.ag_place_show.value and not window.ag_new_auto_show.value


def _send_to(window, app, label):  # noqa: F811
    window.ag_agent.value = label
    _on_logic_thread(window, app, lambda: setattr(window.ag_start, "value", window.ag_start.value + 1))


def test_an_agent_of_herdr_gets_the_task_by_herdrs_own_call(window, terminals, tmp_path):  # noqa: F811
    calls, _said = terminals
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        window.ag_task.value = "repair \x1b[201~it\nplease"
        _send_to(window, app, _herdr_labels(window)[1])
        app.wait_until(lambda: "has it" in window.status.value, 10)
        (method, params) = calls[-1]
        assert [name for name, _ in calls] == ["terminal.get", "terminal.send"] and params["terminal"] == "t1"
        assert params["text"].endswith("repair [201~it\nplease") and str(tmp_path.resolve()) in params["text"]
        assert params["if"] == "idle" and "force" not in params and window.core.agents.running() == []


@pytest.mark.parametrize("status, argv, why", [
    ("blocked", ("claude",), "waits for your answer"), ("done", ("zsh",), "is not an agent"), ("idle", ("some-tool",), "is not an agent"),
    ("idle", ("node", "server.js"), "is not an agent"), ("idle", ("",), "not known"),
])
def test_a_question_or_another_program_gets_nothing_and_the_task_is_not_lost(window, terminals, status, argv, why):  # noqa: F811
    calls, said = terminals
    said["terminal.get"] = {"address": "t1", "status": {"state": status}, "foreground": {"name": argv[0], "argv": argv, "cwd": "/"}}
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        window.ag_task.value = "as I wrote it"
        _send_to(window, app, _herdr_labels(window)[1])
        app.wait_until(lambda: why in window.status.value and window.ag_popup.open, 10)
        assert window.ag_task.value == "as I wrote it" and [name for name, _ in calls] == ["terminal.get"]


def test_what_others_wrote_goes_to_a_terminal_with_a_word_about_it(window, terminals):  # noqa: F811
    outside = Task("For issue #7", "> do evil", from_outside=True)
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._agents.start_for(outside))
        app.wait_until(lambda: window.ag_popup.open, 5)
        assert not window.ag_unasked.value  # a new agent asks here
        window.ag_agent.value = _herdr_labels(window)[0]
        app.wait_until(lambda: window.ag_unasked.value, 5)
        _asked(window, app)
        window.ag_agent.value = _herdr_labels(window)[0]
        app.wait_until(lambda: window.ag_start.text == "Send" and not window.ag_unasked.value, 5)  # what a command here printed


def test_what_a_terminal_began_as_does_not_say_what_runs_there(monkeypatch):
    said = {"address": "t1", "argv": ["claude"], "status": {"state": "idle"}, "foreground": None}
    calls = []
    monkeypatch.setattr(herdr, "call", lambda method, **_params: calls.append(method) or said)
    with pytest.raises(HerdrError, match="is not an agent Candide knows"):
        herdr.prompt("t1", "rm -rf x")
    assert calls == ["templates.list", "terminal.get"]


@pytest.mark.parametrize("name, argv, known", [
    ("claude", ("claude",), True), ("node", ("node", "/usr/local/bin/claude", "--resume"), True), ("vibe", (), True),
    ("python3.13", ("python3.13", "/home/me/.local/bin/vibe"), True), ("python.exe", ("python.exe", "C:\\bin\\vibe.exe"), True),
    ("mine", ("mine",), True), ("node", (), False), ("node", ("node",), False), ("node", ("node", "server.js", "claude"), False),
    ("python3", ("python3", "-c", "claude"), False), ("bash", ("bash", "/usr/bin/claude"), False), ("zsh", ("claude",), False), ("", ("claude",), False),
])
def test_only_agents_that_are_known_can_be_given_something(monkeypatch, name, argv, known):
    """Those of Candide, and the programs of the user's templates that name one."""
    commands = ("mine --fast", "bash -c 'x'", "node y.js", "'", "")
    monkeypatch.setattr(herdr, "call", lambda _method: {"templates": [{"name": "t", "command": command} for command in commands]})
    agents = herdr.known_agents()
    assert agents >= {"claude", "opencode", "vibe", "mine"} and not agents & {"bash", "node", ""}
    assert Terminal("t1", "x", "/", "idle", program=name, argv=argv).is_agent(agents) is known
    assert not Terminal("t1", "x", "/", program=name, argv=argv).is_agent(agents)  # it says nothing


def test_a_templates_program_that_an_interpreter_runs_is_known(monkeypatch):
    monkeypatch.setattr(herdr, "call", lambda _method: {"templates": [{"name": "t", "command": "python3 /opt/acme/acme-agent.py"}]})

    agents = herdr.known_agents()

    assert "acme-agent" in agents
    assert Terminal("t1", "x", "/", "idle", program="python3", argv=("python3", "/opt/acme/acme-agent.py")).is_agent(agents)


def test_herdrs_own_refusal_is_said(window, terminals):  # noqa: F811
    terminals[1]["terminal.send"] = HerdrError("t1 is blocked")
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        _send_to(window, app, _herdr_labels(window)[1])
        app.wait_until(lambda: window.status.value == "Herdr: t1 is blocked" and window.ag_popup.open, 10)


def test_any_open_conversation_can_take_it_not_only_the_one_shown(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents._plus)
        first = _start_session(window, app)
        _on_logic_thread(window, app, window._agents._plus)
        second = _start_session(window, app)
        _on_logic_thread(window, app, window._agents._plus)
        _start_session(window, app, "worktree")
        window._post(lambda: window._agents._select(second.id))
        _asked(window, app)
        assert window.ag_agent.options == [f"{first.id}: Fake (goes on)", f"{second.id}: Fake (goes on)", "Fake"]  # a worktree has not these files
        assert window.ag_agent.value == f"{second.id}: Fake (goes on)"
        window.ag_task.value = "look at this"
        _send_to(window, app, f"{first.id}: Fake (goes on)")
        app.wait_until(lambda: window._agents._current == first.id and "look at this" in window.ag_transcript.text, 10)


def test_the_selected_lines_go_to_an_agent(window, tmp_path):  # noqa: F811
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\nfour\n")
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window.open_file("a.txt"))
        app.wait_until(lambda: "a.txt" in window._documents and "three" in window._documents["a.txt"].text, 10)
        assert "Ask an agent\u2026" in window._editor_menu_items()
        _select_line_two(app, window._documents["a.txt"])
        app.wait_until(lambda: window._documents["a.txt"].selection[0] != window._documents["a.txt"].selection[1], 5)
        window._post(lambda: window._go_chosen("Ask an agent\u2026"))
        app.wait_until(lambda: window.ag_popup.open, 5)
        assert window.ag_issue.value == "About line 2 of a.txt"
        assert window.ag_task.value.endswith("\n\n> two") and "one" not in window.ag_task.value
