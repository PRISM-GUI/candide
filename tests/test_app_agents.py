"""The Agents panel: sessions with the fake ACP agent, in a headless window on a trusted git repo."""

import concurrent.futures
import json
import logging
import os
import time
import pathlib
import subprocess
import sys
import threading

import types

import prism
import pytest

from candide.agents.events import Led, MessageChunk, Plan, Prompted, PromptImage, Reported, ThoughtChunk, ToolCall, TurnEnded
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


_PNG = __import__("base64").b64decode(  # one pixel
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _on_logic_thread(window, app, call):
    done = threading.Event()

    def run():
        call()
        done.set()

    window._post(run)
    app.wait_until(done.is_set, 5)


def _fill_and_start(window, place):
    """On the logic thread, as the user's clicks: a value set from the test's thread may come after the click."""
    window.ag_agent.value = "Fake"
    window.ag_place.value = {"folder": "This folder", "worktree": "Its own copy"}[place]
    window.ag_start.value += 1


def _tab_tone(window, title):
    """The dot before a tab's title."""
    return window.ag_shown.marks.get(title)


def _shown_tone(window):
    return _tab_tone(window, _shown_tab(window))


def _shown_tab(window) -> str | None:
    """The title of the shown session's tab."""
    titles, index = window._agents.shown_titles(), window.ag_shown.value
    return titles[index] if 0 <= index < len(titles) else None


def _start(window, app):
    _on_logic_thread(window, app, lambda: _fill_and_start(window, "folder"))
    app.wait_until(lambda: _shown_tab(window) is not None, 10)


def _send(window, app, text):
    _on_logic_thread(window, app, lambda: window._agents.submit(text))


def _rows(window):
    view = window._agents._current_view()
    return [card.line for card in view.transcript.cards()] if view is not None else []


def _echoed(window, word):
    before_mcp = window.ag_transcript.text.split("mcp:")[0]
    return "echo:" in before_mcp and before_mcp.rstrip().endswith(word)


def _fake_processes(tmp_path):
    """This test process's own: other test workers run the same fake agent."""
    argv = ["pgrep", "-P", str(os.getpid()), "-f", str(FAKE_AGENT)]
    if os.name == "nt":
        children = f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={os.getpid()}'"
        # python*: this very search has the agent's name on its command line too
        ours = f"Where-Object {{ $_.Name -like 'python*' -and $_.CommandLine -like '*{FAKE_AGENT.name}*' }}"
        argv = ["powershell", "-NoProfile", "-Command", f"{children} | {ours} | ForEach-Object ProcessId"]
    out = subprocess.run(argv, capture_output=True, text=True)
    return [line for line in out.stdout.split() if line]


def test_the_form_says_what_each_place_means(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, window._agents._plus)
        assert window.ag_place.options == ["This folder", "Its own copy"] and window.ag_place.value == "This folder"
        assert "the files you have here" in window.ag_place_note.value
        _on_logic_thread(window, app, lambda: setattr(window.ag_place, "value", "Its own copy"))
        app.wait_until(lambda: "from your last commit" in window.ag_place_note.value, 5)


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


def test_more_answers_than_buttons_are_listed_by_the_last_one(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit-six")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert [window.ag_ask_2.text, window.ag_ask_3.text] == ["Way 3", "More\u2026"]
        _click(window, app, window.ag_ask_3)
        app.wait_until(lambda: window.quick_open.open, 5)
        assert window.quick_results.to_list() == ["Allow once", "Reject once", *(f"Way {n}" for n in range(3, 7))]
        _on_logic_thread(window, app, lambda: window._quick.open_row(5))
        app.wait_until(lambda: "chose: way6" in window.ag_transcript.text, 10)


def test_an_answer_from_the_list_never_reaches_another_session(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit-six")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _click(window, app, window.ag_ask_3)
        app.wait_until(lambda: window.quick_open.open, 5)
        agents, answered = window._agents, []
        first = agents._current_view()
        other = types.SimpleNamespace(id="another", pending=first.pending)  # asks "call-1" too
        real = agents._current_view

        def answer_on_another():
            agents._answer_pending = answered.append
            agents._current_view = lambda: other
            window._quick.open_row(5)
            agents._current_view = real

        _on_logic_thread(window, app, answer_on_another)
        assert answered == []


def test_tool_calls_show_in_the_chat_as_plain_text(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        app.wait_until(lambda: "Edit a.txt" in window.ag_transcript.text, 10)
        assert "[" not in window.ag_transcript.text.split("Edit a.txt")[1].partition("\n")[0]


def test_the_diff_link_of_a_tool_call_opens_its_diff(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _on_logic_thread(window, app, lambda: window._agents.link_clicked("diff:call-1"))
        app.wait_until(lambda: "diff:agent:a.txt" in window.open_files.to_list(), 5)


def test_a_click_opens_what_the_agent_thought_and_another_closes_it(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        agents = window._agents

        def think():
            agents._current_view().transcript.add(ThoughtChunk("a deep idea"))
            agents._render()

        _on_logic_thread(window, app, think)
        app.wait_until(lambda: "Thinking" in window.ag_transcript.text, 5)
        assert "a deep idea" not in window.ag_transcript.text
        _on_logic_thread(window, app, lambda: agents.link_clicked("thinking:0"))
        app.wait_until(lambda: "a deep idea" in window.ag_transcript.text, 5)
        _on_logic_thread(window, app, lambda: agents.link_clicked("thinking:0"))
        app.wait_until(lambda: "a deep idea" not in window.ag_transcript.text, 5)


def test_a_command_of_the_agent_shows_with_its_output_folded_until_a_click(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        agents = window._agents
        printed = "\n".join(f"line {n}" for n in range(30))
        call = ToolCall("t1", "meson test", "execute", "completed", (), (), "meson test -C build", "Run the tests", printed)
        _on_logic_thread(window, app, lambda: agents._event(agents._current, call))
        app.wait_until(lambda: "meson test -C build" in window.ag_transcript.text and "Run the tests" in window.ag_transcript.text, 5)
        assert "line 29" not in window.ag_transcript.text
        _on_logic_thread(window, app, lambda: agents.link_clicked("output:t1"))
        app.wait_until(lambda: "line 29" in window.ag_transcript.text, 5)
        _on_logic_thread(window, app, lambda: agents.link_clicked("output:t1"))
        app.wait_until(lambda: "line 29" not in window.ag_transcript.text, 5)


def test_a_link_opens_a_known_diff_a_web_address_or_a_file_of_the_project(window, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        tabs = window.open_files.to_list()
        _on_logic_thread(window, app, lambda: window._agents.link_clicked("diff:call-9"))
        _on_logic_thread(window, app, lambda: window._agents.link_clicked("file:///etc/passwd"))
        assert opened == []
        _on_logic_thread(window, app, lambda: window._agents.link_clicked("https://example.com"))
        assert opened == ["https://example.com"]
        assert window.open_files.to_list() == tabs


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


def test_a_question_with_a_long_text_shows_it_whole(window):
    """A commit's diff: nothing is allowed unseen."""
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        running = window.core.agents.running()[0]
        from agents.test_sessions import _call

        caller = threading.Thread(
            target=lambda: _call(running.mcp_url, window.core.agents._tokens[running.id], "demo.delete", {"path": "a.txt\n-one\n+two"}), daemon=True,
        )
        caller.start()
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert window.ag_ask_whole_has.value and "-one\n  +two" in window.ag_ask_whole.text
        assert "+two" not in window.ag_ask_text.value
        _click(window, app, window.ag_ask_1)
        caller.join(10)
        assert not window.ag_ask_whole_has.value


def test_a_session_opened_elsewhere_is_selected_on_its_first_event(window):
    with prism.headless(window, timeout=20) as app:
        session_id = window.core.agents.open("fake", "folder", False)
        window.core.agents.get(session_id).session.prompt("hello")
        app.wait_until(lambda: _shown_tab(window) is not None, 10)
        assert _shown_tab(window).startswith(f"{session_id}:")


def test_the_saved_layout_has_version_7_and_the_agents_panel(window):
    persist = window.core.persist_dir
    window.close()
    payload = json.loads((persist / "layout.kept").read_text())
    assert payload["version"] == 7
    assert "agents" in [entry["name"] for entry in payload["auto_hidden"]]


def test_closing_the_window_leaves_no_fake_agent_process(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "hello")
        app.wait_until(lambda: _echoed(window, "hello"), 10)
        assert _fake_processes(tmp_path)
    window.close()
    assert _fake_processes(tmp_path) == []


def _start_session(window, app, place="folder"):
    before = len(window.core.agents.running())
    _on_logic_thread(window, app, lambda: _fill_and_start(window, place))
    app.wait_until(lambda: len(window.core.agents.running()) > before, 10)
    app.wait_until(lambda: window._agents._current == window.core.agents.running()[-1].id, 10)
    return window.core.agents.running()[-1]


def _choose(window, app, label):
    _on_logic_thread(window, app, lambda: window._agents._more_chosen(label))


def _call_in_thread(window, results, path="a.txt"):
    from agents.test_sessions import _call, _text

    running = window.core.agents.running()[0]
    token = window.core.agents._tokens[running.id]
    thread = threading.Thread(
        target=lambda: results.append(_text(_call(running.mcp_url, token, "demo.delete", {"path": path}))),
        daemon=True,
    )
    thread.start()
    return thread


def test_close_forgets_the_session_even_when_its_end_event_arrives_after(window):
    with prism.headless(window, timeout=20) as app:
        running = _start_session(window, app)
        _choose(window, app, "Close")
        app.wait_until(lambda: running.ended, 10)
        _on_logic_thread(window, app, lambda: None)
        _on_logic_thread(window, app, lambda: None)
        assert window._agents._views == {}
        assert window.ag_tabs.to_list() == []


def _close_tab(window, app, session_id):
    """Its tab's close button."""
    _on_logic_thread(window, app, lambda: window.ag_tabs.erase(window._agents._ids_in_tabs().index(session_id)))


def test_each_session_has_a_tab_and_closing_one_closes_its_session(window):
    with prism.headless(window, timeout=30) as app:
        first, second = _start_session(window, app), _start_session(window, app)
        app.wait_until(lambda: window._agents._ids_in_tabs() == [first.id, second.id], 5)
        assert _shown_tab(window).startswith(f"{second.id}:")
        _on_logic_thread(window, app, lambda: setattr(window.ag_shown, "value", 0))
        app.wait_until(lambda: window._agents._current == first.id, 5)
        _close_tab(window, app, first.id)
        app.wait_until(lambda: first.ended, 10)
        app.wait_until(lambda: window._agents._ids_in_tabs() == [second.id] and window._agents._current == second.id, 5)
        assert not second.ended


def test_the_shown_chat_stays_while_its_title_changes_and_other_tabs_close(window):
    built = []
    build = window._agents._build_page
    window._agents._build_page = lambda vb, item: (built.append(item), build(vb, item))
    with prism.headless(window, timeout=30) as app:
        first, second = _start_session(window, app), _start_session(window, app)
        _on_logic_thread(window, app, lambda: setattr(window.ag_shown, "value", 0))
        app.wait_until(lambda: window._agents._current == first.id, 5)
        _on_logic_thread(window, app, lambda: None)
        before = len(built)
        _close_tab(window, app, second.id)
        app.wait_until(lambda: second.ended, 10)

        def rename() -> None:
            window._agents._views[first.id].doing = "reads the tests"
            window._agents._show_choices()

        _on_logic_thread(window, app, rename)
        app.wait_until(lambda: _shown_tab(window) == f"{first.id}: {window._agents._views[first.id].title} · reads the tests", 5)
        _on_logic_thread(window, app, lambda: None)
        assert built[before:] == []


def test_closing_the_tab_of_an_agent_that_works_asks_first(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app)
        _send(window, app, "edit")  # it waits for an answer: its turn goes on
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _close_tab(window, app, running.id)
        app.wait_until(lambda: window.ag_discard_popup.open, 5)
        assert "still working" in window.ag_discard_text.value and window.ag_discard_yes.text == "Close"
        app.wait_until(lambda: window._agents._ids_in_tabs() == [running.id], 5)  # back until the user says yes
        assert not running.ended
        _click(window, app, window.ag_discard_yes)
        app.wait_until(lambda: running.ended and window.ag_tabs.to_list() == [], 10)


def test_a_tab_dragged_takes_its_session_along(window):
    with prism.headless(window, timeout=30) as app:
        first, second = _start_session(window, app), _start_session(window, app)
        app.wait_until(lambda: window._agents._ids_in_tabs() == [first.id, second.id], 5)
        _on_logic_thread(window, app, lambda: window.ag_tabs.move(1, 0))
        app.wait_until(lambda: list(window._agents._views) == [second.id, first.id], 5)
        _on_logic_thread(window, app, lambda: window._agents._event(first.id, TurnEnded("end_turn")))  # its title changes: the order stays
        app.wait_until(lambda: window._agents._ids_in_tabs() == [second.id, first.id] and _tab_tone(window, window._agents.shown_titles()[1]) == "added", 5)
        assert not first.ended and not second.ended


def test_a_key_goes_to_the_tab_of_that_place(window):
    with prism.headless(window, timeout=30) as app:
        first, second = _start_session(window, app), _start_session(window, app)
        assert window._menu_bar._keys["agents.tab_1"] == "Ctrl+1" and window._menu_bar._keys["agents.tab_9"] == "Ctrl+9"
        _on_logic_thread(window, app, lambda: window._menu_bar._choose("view_menu", "Agent 1"))
        app.wait_until(lambda: window._agents._current == first.id, 5)
        _on_logic_thread(window, app, lambda: window._menu_bar._choose("view_menu", "Agent 3"))
        assert window._agents._current == first.id
        _on_logic_thread(window, app, lambda: window._menu_bar._choose("view_menu", "Agent 2"))
        app.wait_until(lambda: window._agents._current == second.id, 5)
        app.press_keys(["Ctrl+1"])
        app.wait_until(lambda: window._agents._current == first.id, 5)


def test_the_menu_has_an_item_for_each_tab_of_an_agent(window):
    offered = lambda: [text for text, _act in window._menu_bar.actions() if "View: Agent " in text]  # noqa: E731
    with prism.headless(window, timeout=30) as app:
        assert offered() == []
        first, _second = _start_session(window, app), _start_session(window, app)
        app.wait_until(lambda: offered() == ["View: Agent 1  (Ctrl+1)", "View: Agent 2  (Ctrl+2)"], 5)
        _close_tab(window, app, first.id)
        app.wait_until(lambda: offered() == ["View: Agent 1  (Ctrl+1)"] and "agent.2" not in window._menu_bar.needs(), 10)


def test_a_sub_agent_has_its_tab_after_its_leaders(window):
    with prism.headless(window, timeout=30) as app:
        leader, other, sub = (_start_session(window, app) for _ in range(3))
        app.wait_until(lambda: window._agents._ids_in_tabs() == [leader.id, other.id, sub.id], 5)
        _on_logic_thread(window, app, lambda: window._agents._event(sub.id, Led(leader.id, "Fake", "from the leader's work (1a2b3c4)")))
        app.wait_until(lambda: window._agents._ids_in_tabs() == [leader.id, sub.id, other.id], 5)
        titles = window._agents.shown_titles()
        assert titles[0].startswith(f"{leader.id}: Fake · leads 1 agent") and titles[1].startswith(f"{sub.id}: Fake · for {leader.id}")
        _on_logic_thread(window, app, lambda: setattr(window.ag_shown, "value", 1))
        app.wait_until(lambda: f"Started by agent {leader.id} (Fake), from the leader's work (1a2b3c4)" in window.ag_transcript.text, 5)
        assert window.ag_header.value.endswith(", from the leader's work (1a2b3c4)")


def test_the_tab_and_the_line_under_the_chat_say_what_the_agent_does(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app)
        tell = lambda event: _on_logic_thread(window, app, lambda: window._agents._event(running.id, event))
        tell(Prompted("build it"))
        app.wait_until(lambda: window.ag_busy.value and window.ag_activity.value.startswith("Working\u2026 ("), 5)
        assert _shown_tone(window) == "info" and window.ag_activity_show.value
        tell(ToolCall("t1", "meson compile", "execute", "in_progress", (), ()))
        app.wait_until(lambda: window.ag_activity.value.startswith("Running meson compile\u2026"), 5)
        tell(TurnEnded("end_turn"))
        app.wait_until(lambda: window.ag_activity.value.startswith("Done in ") and not window.ag_busy.value, 5)
        assert _shown_tone(window) is None


def test_a_tab_says_how_far_its_agent_is_in_its_plan_with_its_sub_agents(window):
    with prism.headless(window, timeout=30) as app:
        leader, sub = _start_session(window, app), _start_session(window, app)
        tell = lambda id, event: _on_logic_thread(window, app, lambda: window._agents._event(id, event))
        tell(sub.id, Led(leader.id, "Fake"))
        tell(leader.id, Plan((("Read the code", "completed"), ("Run the tests", "in_progress"), ("Fix", "pending"))))
        tell(sub.id, Plan((("Write a test", "completed"), ("Check it", "pending"))))
        app.wait_until(lambda: "1/3 · Run the tests" in window._agents.shown_titles()[0], 5)
        assert "sub-agents 1/2" in window._agents.shown_titles()[0]
        assert "1/2" in window._agents.shown_titles()[1]
        other = _start_session(window, app)
        tell(other.id, Reported(2, 4, "running the tests", "blocked"))  # an agent without a plan, with agents.report_progress
        app.wait_until(lambda: "1/4 · running the tests" in window._agents.shown_titles()[2], 5)


def test_the_timeline_tab_shows_the_plan_of_the_agent_shown_and_a_step_opened_its_tool_calls(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app)
        tell = lambda event: _on_logic_thread(window, app, lambda: window._agents._event(running.id, event))
        tell(Prompted("fix it"))
        tell(Plan((("Read the code", "in_progress"), ("Fix", "pending"))))
        tell(ToolCall("t1", "Read a.txt", "read", "completed", (), ()))
        _on_logic_thread(window, app, lambda: window._agents._more_chosen("Timeline"))
        app.wait_until(lambda: window.current_file.value == "timeline:", 5)
        table = window.tl_table
        texts = lambda: [table.cell_text(row, 0) for row in range(table.row_count()) if not table.row_depth(row) or table.row_open(row - 1)]
        app.wait_until(lambda: texts() == ["Fix", "Read the code  (1 tool call)"], 5)
        assert window.tl_said.value.startswith("0 of 2 steps done, in ")
        now = table.cell_graph(1, 0)
        assert now["labels"] == [("now", 1, "info")] and table.cell_graph(0, 0)["hollow"]
        assert now.get("pulse", False) and "pulse" not in table.cell_graph(0, 0)
        _on_logic_thread(window, app, lambda: table.set_row_open(1, True))  # its arrow, or Right
        app.wait_until(lambda: texts()[2:] == ["\u2699 Read a.txt"], 5)
        assert table.row_depth(2) == 1
        tell(Plan((("Read the code", "completed"), ("Fix", "in_progress"))))
        app.wait_until(lambda: window.tl_said.value.startswith("1 of 2"), 5)
        assert "estimate" not in window.tl_said.value  # one step done tells too little
        tell(Plan((("Read the code", "completed"), ("Fix", "completed"), ("Check", "in_progress"), ("Tell", "pending"))))
        app.wait_until(lambda: window.tl_said.value.endswith("left (an estimate)"), 5)


def test_the_timeline_has_a_branch_for_each_sub_agent_and_a_node_for_each_commit(window):
    with prism.headless(window, timeout=30) as app:
        sub = _start_session(window, app)
        leader = _start_session(window, app, "worktree")
        tell = lambda id, event: _on_logic_thread(window, app, lambda: window._agents._event(id, event))
        tell(leader.id, Plan((("Split the work", "in_progress"),)))
        tell(sub.id, Led(leader.id, "Fake"))
        tell(sub.id, Plan((("Write a test", "in_progress"),)))
        (leader.worktree.path / "b.txt").write_text("b\n")
        _git(leader.worktree.path, "add", "-A")
        _git(leader.worktree.path, "commit", "-m", "Add b")
        _on_logic_thread(window, app, lambda: window._agents._more_chosen("Timeline"))
        rows = lambda: [(row.text, row.lane) for row in window.tl_table.rows]
        app.wait_until(lambda: ("Add b", 0) in rows(), 10)
        others = [row for row in rows() if row != ("Add b", 0)]  # a commit's time is in whole seconds: its place may vary here
        assert others == [("Write a test", 1), (f"Sub-agent {sub.id} started", 1), ("Split the work", 0)]


def test_a_question_of_the_agent_is_said_under_the_chat(window):
    with prism.headless(window, timeout=30) as app:
        _start_session(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_activity.value == "Waiting for your answer", 10)
        assert _shown_tone(window) == "warning"
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: window.ag_activity.value.startswith("Done in "), 10)


def test_a_tick_that_comes_after_the_end_starts_no_other(window):
    with prism.headless(window, timeout=30) as app:
        _start_session(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window._agents._ticking is not None, 10)
        _on_logic_thread(window, app, lambda: (window._agents.stop(), window._agents._ticked()))
        assert window._agents._ticking is None


def test_cancelling_a_turn_clears_the_permission_box(window):
    with prism.headless(window, timeout=20) as app:
        running = _start_session(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _on_logic_thread(window, app, lambda: window._agents._event(running.id, TurnEnded("cancelled")))
        assert not window.ag_ask_has.value
        assert any(row.endswith("cancelled") for row in _rows(window))


def _busy(window, app):
    """An agent in the middle of its turn: it waits for an answer."""
    _start(window, app)
    _send(window, app, "edit")
    app.wait_until(lambda: window.ag_ask_has.value, 10)


def test_messages_written_meanwhile_go_one_after_the_other(window):
    with prism.headless(window, timeout=30) as app:
        _busy(window, app)
        _on_logic_thread(window, app, lambda: setattr(window.ag_prompt, "value", "then this"))
        _send(window, app, "then this\nand more")
        assert window.ag_prompt.value == "" and window.ag_next.value == "Next: then this"
        _send(window, app, "and that")
        assert window.ag_next.value == "Next: then this  (+1)" and "then this" not in window.ag_transcript.text
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: "echo: and that" in window.ag_transcript.text and not window.ag_busy.value, 10)
        text = window.ag_transcript.text
        assert text.index("then this") < text.index("and that") and not window.ag_next_show.value


def test_a_waiting_message_is_delivered_now(window):
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        _send(window, app, "work")
        app.wait_until(lambda: "Work" in window.ag_transcript.text, 10)
        _send(window, app, "another way")
        assert window.ag_next.value == "Next: another way"
        _click(window, app, window.ag_next_now)
        app.wait_until(lambda: "echo: another way" in window.ag_transcript.text and not window.ag_busy.value, 10)
        assert not window.ag_next_show.value and "cancelled" not in window.ag_transcript.text
        assert window.ag_prompt.value == ""


def test_a_waiting_message_is_taken_back_with_its_picture(window):
    with prism.headless(window, timeout=30) as app:
        _busy(window, app)
        attachments = window._agents._attachments
        _on_logic_thread(window, app, lambda: attachments.add_image("image/png", b"one"))
        _send(window, app, "see this")
        assert attachments.attached == [] and not window.ag_attached_show.value
        _set(window, app, window.ag_prompt, "something else")
        _click(window, app, window.ag_next_back)
        assert window.ag_prompt.value == "something else" and window.ag_next_show.value  # nothing typed is lost
        _set(window, app, window.ag_prompt, "")
        _click(window, app, window.ag_next_back)
        assert window.ag_prompt.value == "see this" and not window.ag_next_show.value
        assert [each.image for each in attachments.attached] == [PromptImage("image/png", b"one")]
        assert window.ag_attached_show.value and "Picture 1" in window._agents._attachments.shown()


def test_a_message_waiting_when_the_user_stops_the_agent_is_not_sent(window):
    with prism.headless(window, timeout=30) as app:
        _busy(window, app)
        _send(window, app, "then this")
        _click(window, app, window.ag_cancel)
        app.wait_until(lambda: not window.ag_busy.value, 10)
        app.wait_until(lambda: window.ag_prompt.value == "then this", 5)
        assert "then this" not in window.ag_transcript.text


def test_stop_ends_the_session_and_its_agent_process(window, tmp_path):
    with prism.headless(window, timeout=20) as app:
        running = _start_session(window, app)
        _choose(window, app, "Stop")
        app.wait_until(lambda: running.ended, 10)
        app.wait_until(lambda: _fake_processes(tmp_path) == [], 10)


def test_merge_then_discard_a_worktree_session_report_in_the_transcript(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        assert running.worktree is not None and running.worktree.path.exists()
        _choose(window, app, "Merge")
        app.wait_until(lambda: len(_rows(window)) >= 1, 15)
        merged = len(_rows(window))
        _choose(window, app, "Discard")
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        assert running.worktree.path.exists()
        _click(window, app, window.ag_discard_yes)
        app.wait_until(lambda: not running.worktree.path.exists(), 15)
        app.wait_until(lambda: len(_rows(window)) > merged, 15)


def test_a_leftover_worktree_is_listed_and_discarded(window):
    from candide.agents import worktree

    wt = worktree.create(window.core.workspace.root, "fake")
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents.start)
        app.wait_until(lambda: window.ag_has_left.value, 10)
        assert window.ag_left_text.value.endswith(wt.branch)
        _click(window, app, window.ag_left_discard)
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        assert wt.path.exists()
        assert wt.branch in window.ag_discard_text.value
        _click(window, app, window.ag_discard_yes)
        app.wait_until(lambda: not wt.path.exists(), 15)
        app.wait_until(lambda: not window.ag_has_left.value, 10)


def test_a_leftover_owned_by_a_session_is_refused_with_a_message(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        _on_logic_thread(
            window,
            app,
            lambda: window._agents._leftover(window.core.agents.merge_leftover, running.worktree),
        )
        app.wait_until(lambda: "belongs to a session" in window.status.value, 10)


def test_switching_sessions_keeps_a_pending_ask_and_marks_the_other_one(window):
    with prism.headless(window, timeout=30) as app:
        first = _start_session(window, app)
        _send(window, app, "edit")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        second = _start_session(window, app)
        assert not window.ag_ask_has.value
        marked = [label for label in window._agents.shown_titles() if label.startswith(f"{first.id}:")]
        assert marked and _tab_tone(window, marked[0]) == "warning"
        window.ag_shown.value = window._agents.shown_titles().index(marked[0])
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        assert window.ag_ask_text.value == "Edit a.txt"
        assert second.id != first.id


def test_an_answer_not_read_has_a_dot_in_the_list_until_its_session_is_shown(window):
    dotted = lambda: [label for label in window._agents.shown_titles() if _tab_tone(window, label) == "added"]
    with prism.headless(window, timeout=30) as app:
        first, second = _start_session(window, app), _start_session(window, app)
        end = lambda session, reason: _on_logic_thread(window, app, lambda: window._agents._event(session.id, TurnEnded(reason)))
        end(second, "end_turn")  # in sight
        end(first, "cancelled")
        _on_logic_thread(window, app, lambda: None)
        assert dotted() == []
        end(first, "end_turn")
        app.wait_until(lambda: len(dotted()) == 1 and dotted()[0].startswith(f"{first.id}: "), 5)
        for session in (first, second):
            _on_logic_thread(window, app, lambda session=session: window._agents._select(session.id))
            assert dotted() == []  # read


def test_switching_auto_on_answers_the_waiting_approval(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        results = []
        caller = _call_in_thread(window, results)
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _on_logic_thread(window, app, lambda: setattr(window.ag_auto, "value", True))
        caller.join(10)
        assert results and "refused" not in results[0]
        app.wait_until(lambda: not window.ag_ask_has.value, 10)


def test_a_second_quick_click_never_answers_the_next_item(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        results = []
        _call_in_thread(window, results, "a.txt")
        app.wait_until(lambda: window.ag_ask_has.value, 10)
        _call_in_thread(window, results, "b.txt")
        app.wait_until(lambda: len(window._agents._current_view().pending) == 2, 10)
        _click(window, app, window.ag_ask_0)
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: len(results) == 1, 10)
        time.sleep(0.8)
        assert len(results) == 1
        assert window.ag_ask_has.value
        time.sleep(0.5)
        _click(window, app, window.ag_ask_0)
        app.wait_until(lambda: len(results) == 2, 10)


def test_a_changed_file_reloads_when_clean_and_stays_when_modified(window):
    root = window.core.workspace.root
    (root / "b.txt").write_text("b\n")
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: (window._open("a.txt"), window._open("b.txt")))
        _on_logic_thread(window, app, lambda: window._modified.add("b.txt"))  # first: the folder is watched too
        (root / "a.txt").write_text("changed a\n")
        (root / "b.txt").write_text("changed b\n")
        _on_logic_thread(window, app, lambda: window._workspace_changed({"a.txt", "b.txt"}))
        app.wait_until(lambda: window._documents["a.txt"].text == "changed a\n", 10)
        assert window._documents["b.txt"].text == "b\n"


def test_a_failing_leftover_read_is_logged_and_empty(window, caplog):
    def boom():
        raise RuntimeError("git broke")

    window.core.agents.leftovers = boom
    with caplog.at_level(logging.ERROR):
        assert window._agents._read_leftovers() == []
    assert "git broke" in caplog.text


def test_commands_that_run_build_debug_or_download_ask_the_user(window):
    mutating = {info.name for info in window.core.commands.list() if info.mutating}

    assert {
        "window.save",
        "window.run_file",
        "window.run_target",
        "window.debug_file",
        "window.debug_target",
        "window.update_syntax",
    } <= mutating


def test_cancelling_the_discard_question_keeps_the_worktree(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        _choose(window, app, "Discard")
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        _click(window, app, window.ag_discard_no)
        app.wait_until(lambda: not window.ag_discard_popup.open, 10)
        time.sleep(0.5)
        assert running.worktree.path.exists()


def test_closing_a_worktree_session_leaves_its_worktree_listed(window):
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app, "worktree")
        _choose(window, app, "Close")
        app.wait_until(lambda: window.ag_has_left.value, 15)
        assert window.ag_left_text.value.endswith(running.worktree.branch)


def _places_in_panel(window, app, handles):
    """Where each is in the Agents panel, brought out of its side bar; [] with a PRISM that cannot say."""
    if not hasattr(app, "rect"):
        return []
    _on_logic_thread(window, app, lambda: window._reveal_panel("agents"))
    app.wait_until(lambda: all(app.rect(handle) for handle in handles), 5)
    return [app.rect(handle) for handle in handles]


def test_leftover_worktrees_are_one_line_whatever_their_number(window):
    """A list there took 40% of the panel for one row: a line with a choice when there are several, none without."""
    from candide.agents import worktree

    root = window.core.workspace.root
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents.start)
        _on_logic_thread(window, app, lambda: None)
        assert not window.ag_has_left.value  # none: nothing shown
        first = worktree.create(root, "fake")
        _on_logic_thread(window, app, window._agents.start)
        app.wait_until(lambda: window.ag_has_left.value, 10)
        assert not window.ag_left_many.value and window._agents.leftover_shown() == first
        others = [worktree.create(root, "fake") for _ in range(2)]
        _on_logic_thread(window, app, window._agents.start)
        app.wait_until(lambda: window.ag_left_many.value, 10)
        assert window.ag_left_text.value == "Leftovers (3)"
        assert window._agents.leftover_tip("Merge {} into your branch") == f"Merge {first.branch} into your branch"
        if places := _places_in_panel(window, app, [window.ag_left_text]):
            assert places[0][3] < 40, places
        assert window.ag_left_pick.options == [wt.branch for wt in [first, *others]]
        _on_logic_thread(window, app, lambda: setattr(window.ag_left_pick, "value", others[1].branch))
        _click(window, app, window.ag_left_discard)
        app.wait_until(lambda: window.ag_discard_popup.open, 10)
        assert others[1].branch in window.ag_discard_text.value


def test_a_folder_session_reads_the_unsaved_text_of_an_open_file(window):
    with prism.headless(window, timeout=20) as app:
        running = _start(window, app) or window.core.agents.running()[0]
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        _on_logic_thread(window, app, lambda: window._documents["a.txt"].set_text("unsaved text\n"))
        _on_logic_thread(window, app, lambda: None)
        window.core.agents.get(running.id).session.prompt("read a.txt")
        app.wait_until(lambda: "read ok: unsaved text" in window.ag_transcript.text, 10)


def test_an_agents_write_to_an_open_file_with_unsaved_edits(window, tmp_path):
    with prism.headless(window, timeout=30) as app:
        running = _start(window, app) or window.core.agents.running()[0]
        _on_logic_thread(window, app, lambda: window._open("a.txt"))
        document = window._documents["a.txt"]
        file = window.core.workspace.root / "a.txt"
        before = file.read_text()

        def type_(text):
            _on_logic_thread(window, app, lambda: document.set_text(text))
            app.wait_until(lambda: "a.txt" in window._modified, 5)

        def ask(prompt, answer):
            app.wait_until(lambda: not running.session.working, 10)
            running.session.prompt(prompt)
            app.wait_until(lambda: answer in window.ag_transcript.text, 10)

        type_("mine\n")
        ask("write a.txt first", "write error: a.txt changed since you read it")
        assert document.text == "mine\n" and file.read_text() == before
        ask("read a.txt", "read ok: mine")
        ask("write a.txt second", "write ok")
        assert document.text == "second\n" and file.read_text() == "second\n"
        assert "a.txt" not in window._modified
        _on_logic_thread(window, app, document.undo)
        assert document.text == "mine\n"


def test_a_session_opening_slowly_does_not_hold_up_palette_commands(window):
    release = threading.Event()
    entered = threading.Event()

    def slow_open(agent, place, auto, project=None, elsewhere=""):
        entered.set()
        release.wait(20)
        raise RuntimeError("never opened")

    window.core.agents.open = slow_open
    with prism.headless(window, timeout=30) as app:
        window.ag_agent.value = "Fake"
        _click(window, app, window.ag_start)
        try:
            assert entered.wait(10)
            assert window._runner.submit(lambda: "done").result(5) == "done"
        finally:
            release.set()


def test_a_past_session_is_offered_and_continues_with_its_chat(window, tmp_path):
    from candide.agents.history import Past
    from candide.ui.agents_window import NEW_SESSION, past_label

    past = Past("fake", "earlier", "folder", "", "Fix the parser", time.time())
    window.core.agents._history.prompted(past.agent, past.conversation, past.place, "", past.title)
    [past] = window.core.agents.past()
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, window._agents._plus)
        assert list(window.ag_past.options) == [NEW_SESSION, past_label(past)]
        assert window.ag_past.value == NEW_SESSION and window.ag_is_new.value
        window.ag_past.value = past_label(past)
        app.wait_until(lambda: not window.ag_is_new.value, 5)
        _click(window, app, window.ag_start)
        app.wait_until(lambda: "first answer" in window.ag_transcript.text, 15)
        assert "first question" in window.ag_transcript.text
        _on_logic_thread(window, app, window._agents._plus)
        assert list(window.ag_past.options) == [NEW_SESSION] and window.ag_is_new.value


def test_a_long_replay_is_drawn_a_few_times_not_once_per_event(window):
    from candide.agents.events import ToolCall, UserMessage

    with prism.headless(window, timeout=40) as app:
        _start(window, app)
        side, draws = window._agents, []
        session_id, render = side._current, side._render
        side._render = lambda: (draws.append(1), render())

        def replay():  # the events queue up while the logic thread is busy, as on a real replay
            for number in range(600):
                side._event_from_thread(session_id, UserMessage("word " * 200))
                side._event_from_thread(session_id, ToolCall(f"c{number}", "Read a.py", "read", "completed", (), ()))
            side._event_from_thread(session_id, UserMessage("the last one"))

        _on_logic_thread(window, app, replay)
        app.wait_until(lambda: "the last one" in window.ag_transcript.text, 30)
        assert len(draws) < 20


# --- the agent's options, usage and completion -------------------------------------------------


def test_an_edit_asks_once_and_is_counted_once_it_is_written(window):
    """The question, and then the answer, change the line of the call: the header waits for the write."""
    from candide.agents.events import Diff, PermissionAsk, ToolCall

    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        side, session_id = window._agents, window._agents._current
        diff = Diff("a.py", "one = 1\n", "one = 2\n")

        def ask():
            side._event_from_thread(session_id, ToolCall("c1", "Edit a.py", "edit", "pending", ("a.py",), (diff,)))
            side._event_from_thread(
                session_id, PermissionAsk(1, "Edit a.py", (("allow", "Allow", "allow_once"),), False, None, tool="c1")
            )

        _on_logic_thread(window, app, ask)
        app.wait_until(lambda: _rows(window) == ["Edit a.py"], 10)
        assert "file changed" not in window.ag_header.value

        _on_logic_thread(window, app, lambda: side._event_from_thread(session_id, ToolCall("c1", "Edit a.py", "edit", "completed", ("a.py",), (diff,))))
        app.wait_until(lambda: window.ag_header.value.endswith("1 file changed"), 10)
        assert _rows(window) == ["Edit a.py \u2014 completed"]


def _set(window, app, handle, value):
    _on_logic_thread(window, app, lambda: setattr(handle, "value", value))


def _type(window, app, text):
    _set(window, app, window.ag_prompt, text)


def _choose_option(window, app, menu, label):
    _on_logic_thread(window, app, lambda: window._agents._option_chosen(menu, label))


def test_picking_a_model_asks_the_agent_and_shows_what_it_answers(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window.ag_usage.value == "Opus · Medium · Ask", 10)
        assert window.ag_mode.items == ["Ask", "Plan"]
        assert window.ag_others.items == ["Fast", "Helper"]
        _choose_option(window, app, "model", "Haiku")
        app.wait_until(lambda: not window.ag_thought_level_show.value, 10)  # it has no effort
        assert window.ag_model.checked("Haiku") is True
        assert window.ag_usage.value == "Haiku · Ask"
        _choose_option(window, app, "model", "Broken")
        app.wait_until(lambda: any("no such model" in row for row in _rows(window)), 10)
        assert window.ag_model.checked("Haiku") is True


def test_a_new_session_starts_with_the_model_last_picked_but_not_its_mode(window):
    with prism.headless(window, timeout=40) as app:
        _start(window, app)
        app.wait_until(lambda: window.ag_usage.value == "Opus · Medium · Ask", 10)
        _choose_option(window, app, "thought_level", "High")
        app.wait_until(lambda: window.ag_usage.value == "Opus · High · Ask", 10)
        _choose_option(window, app, "mode", "Plan")
        app.wait_until(lambda: window.ag_usage.value == "Opus · High · Plan", 10)
        first = _shown_tab(window)
        _start(window, app)
        app.wait_until(lambda: _shown_tab(window) != first and window.ag_usage.value == "Opus · High · Ask", 10)


def test_a_tick_shows_what_the_agent_has_not_what_was_clicked(window):
    """PRISM flips a check item's mark by itself when it is chosen."""
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window.ag_model.items == ["Opus", "Haiku", "Broken"], 10)
        _on_logic_thread(window, app, lambda: window._reveal_panel("agents"))
        window.ag_model.items = [
            {"text": "Opus", "checked": True, "shortcut": "Ctrl+Alt+7"},
            {"text": "Broken", "checked": False, "shortcut": "Ctrl+Alt+9"},
        ]
        app.wait_until(lambda: window.ag_model.items == ["Opus", "Broken"], 5)
        app.press_keys(["Ctrl+Alt+9"])
        app.wait_until(lambda: any("no such model" in row for row in _rows(window)), 10)
        app.wait_until(lambda: window.ag_model.checked("Broken") is False, 5)
        assert window.ag_model.checked("Opus") is True


def test_a_long_list_of_models_is_searched(window, monkeypatch):
    monkeypatch.setattr("candide.ui.agent_status._LONG", 2)
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window.ag_model.items == ["Opus", "Choose from 3…"], 10)
        _choose_option(window, app, "model", "Choose from 3…")
        app.wait_until(lambda: window.quick_open.open, 5)
        _set(window, app, window.quick_query, "hai")
        _on_logic_thread(window, app, window._quick.accept)
        app.wait_until(lambda: window.ag_usage.value == "Haiku · Ask", 10)


def test_the_options_menu_sets_a_switch(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window.ag_others_show.value, 10)
        assert window.ag_others.checked("Fast") is False
        _choose_option(window, app, "others", "Fast")
        app.wait_until(lambda: window.ag_others.checked("Fast") is True, 10)


def test_usage_and_plan_are_shown(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "status")
        app.wait_until(lambda: "5-hour limit 42%" in window.ag_usage.value, 10)
        app.wait_until(lambda: "\n50k of 1M tokens (5%) · $0.30" in window.ag_usage.value, 10)  # told apart from the plan
        app.wait_until(lambda: "plan:" in window.ag_transcript.text, 10)
        assert "fix" in window.ag_transcript.text


def test_a_command_is_completed_then_sent(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _type(window, app, "/com")
        app.wait_until(lambda: window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("/com"))
        assert window.ag_prompt.value == "/compact "
        app.wait_until(lambda: not window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("/compact "))
        app.wait_until(lambda: _echoed(window, "/compact"), 10)


def test_a_file_is_completed_and_sent_with_the_prompt(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _type(window, app, "look at @a.t")
        app.wait_until(lambda: window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("look at @a.t"))
        assert window.ag_prompt.value == "look at @a.txt "
        assert window._agents._files_for("look at @a.txt") == [(pathlib.Path("a.txt"), "")]


def test_a_file_completes_in_the_middle_of_the_prompt(window):
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        completion = window._agents._completion
        _on_logic_thread(window, app, lambda: setattr(completion, "_caret", ("read @a.t please", 9)))
        _type(window, app, "read @a.t please")
        app.wait_until(lambda: window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("read @a.t please"))
        assert window.ag_prompt.value == "read @a.txt please" and completion._caret[1] == len("read @a.txt ")
        assert not window.ag_matches_show.value


def test_matches_are_lines_under_the_prompt_the_keys_move_the_one_enter_takes(window):
    (window.core.workspace.root / "a.toml").write_text("")
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        completion = window._agents._completion
        _type(window, app, "@a.")
        app.wait_until(lambda: len(completion.shown()) == 2, 10)
        assert completion.shown()[0].startswith("> ")
        _on_logic_thread(window, app, lambda: completion._key("Down"))
        assert [line.startswith("> ") for line in completion.shown()] == [False, True]
        assert [line.note for line in completion._lines[:2]] == ["", "Enter"]
        if places := _places_in_panel(window, app, completion._lines[:2]):  # two rows, one under the other
            assert all(place[3] < 40 for place in places) and places[1][1] - places[0][1] < 50, places


def test_a_symbol_is_offered_but_enter_still_sends(window, monkeypatch):
    from candide.core.code_model import Symbol
    from candide.core.location import Location, Position, Range

    place = Location("a.txt", Range(Position(4, 0), Position(4, 3)))
    symbol = Symbol(name="twelve", kind="function", location=place, container="")
    found = concurrent.futures.Future()
    found.set_result([symbol])
    monkeypatch.setattr(window.core.code_model, "workspace_symbols_async", lambda name: found)
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _type(window, app, "fix #tw")
        app.wait_until(lambda: window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("fix #tw"))
        app.wait_until(lambda: _echoed(window, "#tw"), 10)
        _type(window, app, "fix #twe")
        app.wait_until(lambda: window.ag_matches_show.value, 5)
        _on_logic_thread(window, app, lambda: window._agents._completion._key("Down"))
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("fix #twe"))
        assert window.ag_prompt.value == "fix `twelve` (a.txt:5) "


def _paste_picture(app, data):
    prism._set_clipboard_image("image/png", data)
    prism.paste()


def _type_in_prompt(window, app, text):
    """Typed by the user, on several lines."""
    for number, line in enumerate(text.split("\n")):
        if number:
            app.press_keys(["Shift+Enter"])
        prism._inject_input([], line)


def _focus_prompt(window, app):
    _on_logic_thread(window, app, lambda: setattr(window.layout, "value", prism.dock_group("agents")))
    for _ in range(40):
        prism._inject_input([], "x")
        time.sleep(0.05)
        if window.ag_prompt.value:
            break
        app.press_keys(["Tab"])
    app.press_keys(["Backspace"])
    app.wait_until(lambda: not window.ag_prompt.value, 5)


def test_a_prompt_of_several_lines_with_a_pasted_picture(window):
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _focus_prompt(window, app)
        _type_in_prompt(window, app, "first line\nsee")
        _paste_picture(app, b"one")
        app.wait_until(lambda: "Picture 1" in window._agents._attachments.shown(), 5)
        _paste_picture(app, b"two")
        app.wait_until(lambda: "Picture 2" in window._agents._attachments.shown(), 5)
        assert window.ag_prompt.value == "first line\nsee"  # the text is left as it is
        _take_out(window, app, 0)  # its cross
        assert "Picture 1" not in window._agents._attachments.shown() and "Picture 2" in window._agents._attachments.shown()
        app.press_keys(["Enter"])
        app.wait_until(lambda: "picture: image/png" in window.ag_transcript.text, 10)
        assert "picture: image/png dHdv" in window.ag_transcript.text  # "two", and not "one"
        assert "b25l" not in window.ag_transcript.text
        assert window.ag_prompt.value == "" and not window.ag_attached_show.value


def _take_out(window, app, index):
    """Its chip's x."""
    attachments = window._agents._attachments
    closes = len(attachments.attached)
    attachments.chips[index].close()
    app.wait_until(lambda: len(attachments.attached) < closes, 5)


def test_each_attachment_is_a_chip_a_picture_with_its_thumbnail(window, tmp_path):
    names = [f"f{index}.txt" for index in range(9)]
    for name in names:
        (tmp_path / name).write_text("x\n")
    with prism.headless(window, timeout=30) as app:
        _start_session(window, app)
        attachments = window._agents._attachments
        _on_logic_thread(window, app, lambda: attachments.add_image("image/png", _PNG))
        _on_logic_thread(window, app, lambda: window._agents.attach([tmp_path / name for name in names]))
        assert [chip.text for chip in attachments.chips] == ["Picture 1", *names]
        assert attachments.chips[0].has_thumbnail and not attachments.chips[1].has_thumbnail
        _take_out(window, app, 0)
        assert [chip.text for chip in attachments.chips] == names and not attachments.chips[0].has_thumbnail


def test_thirty_attachments_are_thirty_chips_on_lines_that_scroll_past_three(window, tmp_path):
    from candide.ui.agent_attachments import FLOW_HEIGHT

    names = [f"attachment_{index}.txt" for index in range(30)]
    for name in names:
        (tmp_path / name).write_text("x\n")
    with prism.headless(window, timeout=30) as app:
        _start_session(window, app)
        attachments = window._agents._attachments
        _on_logic_thread(window, app, lambda: window._agents.attach([tmp_path / name for name in names]))
        assert [chip.text for chip in attachments.chips] == names
        first, second = _places_in_panel(window, app, attachments.chips[:2])
        assert second[1] == first[1] and second[0] >= first[0] + first[2]  # side by side, not one above another
        prompt = app.rect(window.ag_prompt)
        assert prompt[1] - first[1] <= FLOW_HEIGHT + 20  # past three lines, the chips scroll, the prompt stays near


def test_files_go_with_the_prompt_as_their_paths_and_pictures_as_pictures(window, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    (tmp_path / "shot.png").write_bytes(b"one")
    (tmp_path / "data.bin").write_bytes(bytes(range(256)) * 1000)
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        paths = [tmp_path / name for name in ("notes.txt", "shot.png", "data.bin", "notes.txt")]
        _on_logic_thread(window, app, lambda: window._agents.attach([*paths, tmp_path]))
        app.wait_until(lambda: "shot.png" in window._agents._attachments.shown(), 5)  # read aside
        assert window._agents._attachments.shown().count("notes.txt") == 1 and "is a folder" in window.status.value
        _send(window, app, "")  # attachments alone go too
        app.wait_until(lambda: "file: data.bin" in window.ag_transcript.text, 10)
        text = window.ag_transcript.text
        assert "file: notes.txt" in text and "picture: image/png b25l" in text and "file: shot.png" not in text
        assert "data.bin" in text.partition("file:")[0]  # in the bubble, before the agent's answer


def test_nothing_goes_while_a_picture_is_being_read(window, tmp_path):
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        attachments = window._agents._attachments
        _on_logic_thread(window, app, lambda: attachments._reading.add(tmp_path / "slow.png"))
        _on_logic_thread(window, app, lambda: window._agents.submit("look"))
        assert "still being read" in window.status.value and window.ag_prompt.value == ""
        assert not window.ag_next_show.value and "echo: look" not in window.ag_transcript.text


def test_a_file_named_and_attached_goes_once(window, tmp_path):
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _on_logic_thread(window, app, lambda: window._agents.attach([tmp_path / "a.txt"]))
        _send(window, app, "read @a.txt")
        app.wait_until(lambda: "file: a.txt" in window.ag_transcript.text and not window.ag_busy.value, 10)
        assert window.ag_transcript.text.count("file: a.txt") == 1


def test_a_picture_for_an_agent_that_takes_none_goes_as_its_path(window, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_NO_IMAGE", "1")
    (tmp_path / "shot.png").write_bytes(b"one")
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _on_logic_thread(window, app, lambda: window._agents.attach([tmp_path / "shot.png"]))
        assert "takes no pictures: the path of shot.png goes" in window.status.value
        assert window._agents._attachments.attached[0].path == tmp_path / "shot.png"


def test_a_picture_too_large_goes_as_its_path(window, tmp_path, monkeypatch):
    monkeypatch.setattr("candide.ui.agent_attachments.MOST_PICTURE_BYTES", 2)
    (tmp_path / "big.png").write_bytes(b"three")
    with prism.headless(window, timeout=30) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _on_logic_thread(window, app, lambda: window._agents.attach([tmp_path / "big.png"]))
        app.wait_until(lambda: "big.png" in window._agents._attachments.shown(), 5)
        assert "too large" in window.status.value
        assert window._agents._attachments.attached[0].image is None


def test_a_file_of_the_tree_is_attached_from_its_menu(window, tmp_path):
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: window.tree_source.id_of("a.txt") is not None, 10)
        _on_logic_thread(window, app, lambda: setattr(window.files, "selected", window.tree_source.id_of("a.txt")))
        assert "Attach to Agent Prompt" in window._files.menu_items()
        _on_logic_thread(window, app, lambda: window._files.menu_choice("Attach to Agent Prompt"))
        assert "a.txt" in window._agents._attachments.shown() and window._agents._attachments.attached[0].path == tmp_path / "a.txt"


def test_a_picture_is_refused_when_the_agent_takes_none(window, monkeypatch):
    monkeypatch.setenv("FAKE_NO_IMAGE", "1")
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        app.wait_until(lambda: window._agents._commands(), 10)
        _on_logic_thread(window, app, lambda: window._agents._attachments.add_image("image/png", b"one"))
        assert not window.ag_attached_show.value
        assert window.status.value == "This agent takes no pictures"


def test_a_worker_of_a_manager_shows_like_any_session(window):
    with prism.headless(window, timeout=30) as app:
        future = window._run_command("agents.start", task="say hello")
        app.wait_until(future.done, 20)
        app.wait_until(lambda: "say hello" in (_shown_tab(window) or ""), 10)
        app.wait_until(lambda: "echo:" in window.ag_transcript.text and not window.ag_busy.value, 20)
        view = window._agents._current_view()
        assert view.branch == "agent/fake-1" and view.busy is False
        assert window.ag_transcript.text.count("say hello") >= 2  # the task, then the echo


def test_a_session_can_start_in_another_trusted_project(window, tmp_path_factory):
    from candide.core.recent import RecentFolders

    other = tmp_path_factory.mktemp("other")
    _git(other, "init", "-b", "main")
    (other / "b.txt").write_text("b\n")
    _git(other, "add", "-A")
    _git(other, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-m", "first")
    with prism.headless(window, timeout=30) as app:
        window._agents._plus()
        app.wait_until(lambda: window.ag_popup.open, 5)
        assert window.ag_projects_show.value is False  # there is only this one
        Trust().trust(other)
        RecentFolders().add(other)
        window._post(window._agents._plus)
        app.wait_until(lambda: window.ag_projects_show.value, 5)
        window._post(lambda: setattr(window.ag_project, "value", window.ag_project.options[1]))
        app.wait_until(lambda: window.ag_place.options == ["Its own copy"], 5)
        window._post(window._agents._start_clicked)
        app.wait_until(lambda: f"of {other.name}" in window.ag_header.value, 20)
        (id,) = window._agents._views
        assert window.core.agents.get(id).worktree.path.is_relative_to(other.resolve())
        (window.core.workspace.root / "b.txt").write_text("mine\n")
        window.open_file("b.txt")
        app.wait_until(lambda: window.current_path == "b.txt", 5)
        window._modified.add("b.txt")  # not that project's
        (window.core.agents.get(id).worktree.path / "b.txt").write_text("bee\n")
        window._post(lambda: window._agents._more_chosen("Review"))
        app.wait_until(lambda: f"review:{id}:b.txt" in window.open_files.to_list(), 15)
        assert window.rv_title.value.endswith(f" in {other.name}")
        window._post(lambda: window._review.keep("b.txt", 0))
        app.wait_until(lambda: window.rv_done.value, 15)
        assert (other / "b.txt").read_text() == "bee\n"
        assert (window.core.workspace.root / "b.txt").read_text() == "mine\n"
        window._modified.discard("b.txt")


@pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
def test_a_picture_an_agent_names_is_shown_from_the_project_and_offered_from_the_web(window, tmp_path, monkeypatch):
    loaded = []

    def load(address, page, root, allowed=None):
        loaded.append((address, page.parent))
        raise ValueError("none")

    monkeypatch.setattr("candide.core.page_pictures.load", load)
    with prism.headless(window, timeout=20) as app:
        _start(window, app)
        _send(window, app, "![plot](plot.png) ![web](https://example.org/a.png)")
        app.wait_until(lambda: loaded and "echo:" in window.ag_transcript.text, 10)
        assert set(loaded) == {("plot.png", tmp_path)}
        items = []
        _on_logic_thread(window, app, lambda: items.extend(window._agents._pictures.menu_items()))
        assert items == ["Load the picture from example.org: https://example.org/a.png"]
        _on_logic_thread(window, app, lambda: window._agents._pictures.picked(items[0]))
        app.wait_until(lambda: window.status.value == "no picture for https://example.org/a.png: none", 10)


def test_new_words_in_the_chat_keep_the_selection(window):
    """With a PRISM whose set_text replaces the whole text, drawing would take the selection away; a later one keeps it."""
    keeps = hasattr(window.ag_transcript, "observe_selection")
    with prism.headless(window, timeout=30) as app:
        running = _start_session(window, app)
        say = lambda text: _on_logic_thread(window, app, lambda: window._agents._event(running.id, MessageChunk(text)))
        say("first words")
        app.wait_until(lambda: "first words" in window.ag_transcript.text, 5)
        _on_logic_thread(window, app, lambda: window.ag_transcript.set_selections([((0, 0), (0, 3))]))
        app.wait_until(lambda: window.ag_transcript.selection[0] != window.ag_transcript.selection[1], 5)
        say(" and more")
        if keeps:
            app.wait_until(lambda: "first words and more" in window.ag_transcript.text, 5)
            assert window.ag_transcript.selections == [((0, 0), (0, 3))]
            return
        _on_logic_thread(window, app, lambda: None)
        assert "and more" not in window.ag_transcript.text and window._agents._selecting()
        _on_logic_thread(window, app, lambda: window.ag_transcript.set_selections([((0, 0), (0, 0))]))
        app.wait_until(lambda: "first words and more" in window.ag_transcript.text, 5)
