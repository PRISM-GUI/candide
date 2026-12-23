"""A window closes and its core lives on for the next one (docs/superpowers/plans/2026-12-23-project-outlives-window.md)."""

import gc
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import weakref

import prism
import pytest

from candide.app import build_window
from candide.core.agents import AgentSpec
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.window_commands import register_window_commands

pytestmark = pytest.mark.timeout(90)

FAKE_AGENT = pathlib.Path(__file__).parent / "agents" / "fake_agent.py"
FAKE_SPEC = AgentSpec(name="fake", title="Fake", command=(sys.executable, str(FAKE_AGENT)))
NO_WINDOW = "no window is open"


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.agents.sessions.load_agents", lambda: [FAKE_SPEC])
    monkeypatch.setattr("candide.ui.agents_window.load_agents", lambda: [FAKE_SPEC])
    (tmp_path / "a.txt").write_text("one\n")
    for args in (["init", "-b", "main"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["add", "-A"], ["commit", "-m", "first"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    yield core
    core.close()


def _shown(window, act):
    """Runs `act(app)` with `window` on screen, then the window leaves."""
    with prism.headless(window, timeout=30) as app:
        act(app)
    window.close(leave=True)


def _on_logic_thread(window, app, call):
    done = threading.Event()
    window._post(lambda: (call(), done.set()))
    app.wait_until(done.is_set, 5)


def test_a_second_window_opens_on_a_core_the_first_left(core):
    build_window(core).close(leave=True)
    assert core.window is None
    assert core.panels.entries() == []

    def act(app):
        second._post(lambda: second._open("a.txt"))
        app.wait_until(lambda: "a.txt" in second.open_files.to_list(), 10)

    second = build_window(core)
    assert core.window is second
    _shown(second, act)


def test_window_commands_are_offered_without_a_window_and_say_so(core):
    register_window_commands(core)
    register_window_commands(core)  # again: nothing
    names = {info.name for info in core.commands.list()}
    assert {"window.context", "window.show_file", "window.save", "review.keep", "graph.show", "project.new"} <= names
    assert core.commands.run("window.context") == NO_WINDOW
    assert core.commands.run("window.show_file", path="a.txt") == NO_WINDOW
    assert core.commands.run("window.save") == NO_WINDOW
    assert core.commands.run("graph.show", path="a.txt", line=0, character=0) == NO_WINDOW


def test_window_commands_act_on_the_window_of_the_moment(core):
    build_window(core).close(leave=True)
    second = build_window(core)

    def act(app):
        assert core.commands.run("window.show_file", path="a.txt") == "shown"
        app.wait_until(lambda: second.current_path == "a.txt", 10)
        assert core.commands.run("window.context")["file"] == "a.txt"

    _shown(second, act)


def test_work_posted_after_a_window_left_still_runs(core):
    _shown(build_window(core), lambda app: None)
    ran = []
    core.post(lambda: ran.append(1))
    assert ran == [1]
    assert core.current_line() is None


def test_work_with_no_window_runs_one_call_at_a_time(core):
    inside, most = [], []

    def call():
        inside.append(1)
        most.append(len(inside))
        time.sleep(0.01)
        inside.pop()

    threads = [threading.Thread(target=core.post, args=(call,)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert max(most) == 1


def test_a_window_command_answers_while_the_window_closes(core):
    window = build_window(core)
    answers, stop = [], threading.Event()

    def ask():
        while not stop.is_set():
            answers.append(core.commands.run("window.context"))

    thread = threading.Thread(target=ask)
    with prism.headless(window, timeout=30) as app:
        thread.start()
        app.wait_until(lambda: len(answers) > 3, 10)
    window.close(leave=True)
    before = time.monotonic()
    while NO_WINDOW not in answers and time.monotonic() < before + 5:
        time.sleep(0.02)
    stop.set()
    thread.join(5)
    assert not thread.is_alive()
    assert answers[-1] == NO_WINDOW


def test_unsaved_edits_the_user_left_behind_are_gone_in_the_next_window(core):
    first = build_window(core)

    def edit(app):
        _on_logic_thread(first, app, lambda: first._open("a.txt"))
        _on_logic_thread(first, app, lambda: first._documents["a.txt"].replace((0, 0), (0, 0), "lost "))
        app.wait_until(lambda: "a.txt" in first._modified, 10)

    _shown(first, edit)
    second = build_window(core)

    def look(app):
        _on_logic_thread(second, app, lambda: second._open("a.txt"))
        assert second._documents["a.txt"].text == "one\n"
        assert "a.txt" not in second._modified

    _shown(second, look)


def test_closing_without_leave_closes_the_core(core):
    build_window(core).close()
    assert core._closed


_SLOW_BUILD = """project('x', 'c')
custom_target('slow', output: 'slow.txt', build_by_default: true,
              command: [find_program('python3'), '-c', 'import time; time.sleep(3); open("slow.txt", "w").close()'])
executable('x', 'main.c')
"""
needs_meson = pytest.mark.skipif(shutil.which("meson") is None or shutil.which("cc") is None, reason="needs meson and cc")


@pytest.fixture
def building(core):
    root = core.workspace.root
    (root / "meson.build").write_text(_SLOW_BUILD)
    (root / "main.c").write_text("int main(void) { return missing; }\n")
    core.close()
    core = open_workspace(root)
    assert core.commands.run("meson.setup", name="builddir").exit_code == 0
    yield core
    core.close()


@needs_meson
def test_a_build_that_ends_between_two_windows_shows_in_the_second(building):
    first = build_window(building)

    def start(app):
        first._post(lambda: first._build_chosen("Build"))
        app.wait_until(lambda: building.output.running, 20)

    _shown(first, start)
    assert building.output.running  # it goes on
    _wait(lambda: not building.output.running, 40)
    second = build_window(building)

    def look(app):
        app.wait_until(lambda: "missing" in second.build_lines.text, 10)
        app.wait_until(lambda: second.problem_count.value.startswith("1 "), 10)

    _shown(second, look)


@needs_meson
def test_closing_the_core_cancels_the_build(building):
    future = building.builder.submit(building.commands.run, "meson.build")
    _wait(lambda: building.output.running, 20)
    before = time.monotonic()
    building.close()
    assert future.done() and time.monotonic() - before < 2.9


@pytest.fixture
def testing(core):
    (core.workspace.root / "test_slow.py").write_text("import time\n\n\ndef test_slow():\n    time.sleep(3)\n")
    root = core.workspace.root
    core.close()
    core = open_workspace(root)
    yield core
    core.close()


def test_a_test_run_goes_on_when_the_window_leaves(testing):
    first = build_window(testing)

    def start(app):
        first._post(lambda: first._tests.run())
        app.wait_until(lambda: testing.output.running_on("tests"), 20)

    _shown(first, start)
    second = build_window(testing)

    def look(app):
        assert second.tests_busy.value
        app.wait_until(lambda: not second.tests_busy.value, 30)

    _shown(second, look)
    assert testing.commands.run("tests.list") == ["test_slow.py::test_slow  OK"]


def test_a_run_stops_when_the_window_leaves(core):
    (core.workspace.root / "long.py").write_text("import time\ntime.sleep(60)\n")
    first = build_window(core)
    future = core.builder.submit(core.commands.run, "run.file", path="long.py")

    def start(app):
        app.wait_until(lambda: core.output.running_on("run"), 20)

    _shown(first, start)
    future.result(10)
    assert not core.output.running


def _wait(done, seconds):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def _agent(app, window):
    window._agents._opened(window.core.agents.open("fake", "folder", False))
    app.wait_until(lambda: window._agents._current is not None, 10)
    return window._agents._current


def _say(app, window, text):
    _on_logic_thread(window, app, lambda: window._agents.submit(text))


def test_what_was_said_is_in_the_next_window_and_looks_the_same(core):
    first, chats = build_window(core), []

    def talk(app):
        _agent(app, first)
        _say(app, first, "hello there")
        app.wait_until(lambda: "echo:" in first.ag_transcript.text and not first.ag_busy.value, 20)
        _say(app, first, "edit")
        app.wait_until(lambda: first.ag_ask_has.value, 20)
        _on_logic_thread(first, app, lambda: first._agents._answer_pending(0))
        app.wait_until(lambda: not first.ag_busy.value, 20)
        chats.append(first._agents._current_view().transcript.markdown())

    _shown(first, talk)
    second = build_window(core)

    def look(app):
        app.wait_until(lambda: "hello there" in second.ag_transcript.text, 10)
        _on_logic_thread(second, app, lambda: None)
        assert not second.ag_ask_has.value and not second.ag_busy.value
        assert second._agents._current_view().transcript.markdown() == chats[0]

    _shown(second, look)
    assert "**you:** hello there" in chats[0]


def test_a_question_waits_from_one_window_to_the_next(core):
    first = build_window(core)

    def ask(app):
        _agent(app, first)
        _say(app, first, "edit")
        app.wait_until(lambda: first.ag_ask_has.value, 20)
        _say(app, first, "after that")
        assert first.ag_next.value == "Next: after that"

    _shown(first, ask)
    second = build_window(core)

    def answer(app):
        app.wait_until(lambda: second.ag_ask_has.value, 10)
        assert second.ag_next.value == "Next: after that"
        _on_logic_thread(second, app, lambda: second._agents._answer_pending(0))
        app.wait_until(lambda: "echo: after that" in second.ag_transcript.text, 20)

    _shown(second, answer)


def test_an_answered_question_is_not_asked_again_while_the_turn_goes_on(core):
    first = build_window(core)

    def answer(app):
        id = _agent(app, first)
        core.agents.get(id).session.prompt("edit")
        app.wait_until(lambda: first.ag_ask_has.value, 20)
        view = first._agents._views[id]
        ask = next(iter(view.asks.values()))
        # Told, but the agent has not gone on yet: as when the window closes right after the click.
        core.agents.get(id).session.answer = lambda *_: None
        _on_logic_thread(first, app, lambda: first._agents._answer_pending(0))
        assert ask.id

    _shown(first, answer)
    second = build_window(core)

    def look(app):
        app.wait_until(lambda: "chose" in second.ag_transcript.text, 10)
        assert not second.ag_ask_has.value

    _shown(second, look)


def test_a_message_waiting_when_the_window_leaves_is_sent_when_the_turn_ends(core):
    first, ids = build_window(core), []

    def ask(app):
        ids.append(_agent(app, first))
        _say(app, first, "edit")
        app.wait_until(lambda: first.ag_ask_has.value, 20)
        _say(app, first, "after that")

    _shown(first, ask)
    agents, id = core.agents, ids[0]
    permission = next(iter(agents.get(id).session._pending))
    agents.answer(id, permission, "allow", "chose Allow")
    _wait(lambda: not agents.waiting(id) and not agents.is_busy(id), 20)
    assert any("after that" in getattr(event, "text", "") for event in agents.get(id).talk.events())


def test_a_window_that_left_is_freed(core):
    """Each holds its documents, its chats and its drawings: megabytes a window."""
    windows = []
    for _ in range(3):
        window = build_window(core)

        def act(app, window=window):
            _on_logic_thread(window, app, lambda: window._open("a.txt"))
            _agent(app, window)

        _shown(window, act)
        windows.append(weakref.ref(window))
        del window, act
    gc.collect()
    assert [window() is not None for window in windows[:2]] == [False, False]
