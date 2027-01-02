"""Dots on panels and desktop notifications."""

import threading
import time
from concurrent.futures import Future
from types import SimpleNamespace

import prism
import pytest
from test_app_agents import FAKE_SPEC, _git, _on_logic_thread
from test_app_github import folder, github  # noqa: F401

from candide.agents.events import Answered, ApprovalAsk, Prompted, TurnEnded, approval_key
from candide.app import build_window
from candide.core.commands import CALLER
from candide.core.core import open_workspace
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins.github_model import Issue, Run
from candide.ui.busy_rings import QUICK_SECONDS, BusyRings

pytestmark = pytest.mark.timeout(60)


class FakeDesktop:
    def __init__(self):
        self.told = []

    def notify(self, title, text, clicked, _missed):
        self.told.append((title, text, clicked))
        return True

    def close(self):
        pass


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.agents.sessions.load_agents", lambda: [FAKE_SPEC])
    monkeypatch.setattr("candide.ui.agents_window.load_agents", lambda: [FAKE_SPEC])
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    window._news.desktop = FakeDesktop()
    window._news.in_front = lambda: False
    yield window
    window.close()


def _run_ends(window, app, seconds, tone="muted", channel="build", caller=None):
    """A run that lasted `seconds`."""
    news = window._news
    before = CALLER.set(caller)
    try:
        run = window.core.output.start("ninja", channel)
    finally:
        CALLER.reset(before)
    app.wait_until(lambda: run in news._runs, 5)
    start, began = news._runs[run]
    news._runs[run] = (start, began - seconds)
    window.core.output.finish(run, "3 errors" if tone == "error" else "ok", tone)
    app.wait_until(lambda: run not in news._runs, 5)
    _on_logic_thread(window, app, lambda: None)  # what it is told comes after, in the same call


def test_a_failed_build_has_a_dot_until_its_panel_is_shown(window):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._reveal_panel("files"))  # in use: the build leaves it there
        _run_ends(window, app, 0)
        assert window.layout.news == []
        _run_ends(window, app, 0, "error")
        app.wait_until(lambda: window.layout.news == ["build"], 5)
        assert window.layout.news_says["build"].startswith("Build failed: ")
        assert window._news.desktop.told == []  # it took no time
        _on_logic_thread(window, app, lambda: window._reveal_panel("build"))
        app.wait_until(lambda: window.layout.news == [], 5)


def test_a_long_build_is_told_when_the_user_is_elsewhere(window):
    news = window._news
    with prism.headless(window, timeout=20) as app:
        news.in_front = lambda: True
        _run_ends(window, app, 60)
        assert news.desktop.told == []
        news.in_front = lambda: False
        _run_ends(window, app, 60, caller=1)  # an agent's: the end of its turn is told instead
        assert news.desktop.told == []
        _run_ends(window, app, 60)
        ((title, text, clicked),) = news.desktop.told
        assert title.startswith("Build done") and text == "ok"
        clicked()
        app.wait_until(lambda: window.layout.auto_open == "build", 5)
        window.core.settings.set("notify_runs", False)
        _run_ends(window, app, 60)
        assert len(news.desktop.told) == 1


class _Docked(prism.Model):
    layout = prism.dock_layout(prism.dock_group("a"))


needs_ring = pytest.mark.skipif(not hasattr(_Docked().layout, "busy"), reason="a prism-gui without the ring, before 0.1.21")


@needs_ring
def test_a_ring_turns_on_a_panel_while_a_run_goes_on_in_it(window):
    with prism.headless(window, timeout=20) as app:
        output = window.core.output
        first, second = output.start("ninja", "build"), output.start("ninja test", "build")
        app.wait_until(lambda: window.layout.busy == ["build"], 5)
        output.finish(first, "3 errors", "error")
        app.wait_until(lambda: first not in window._news._runs, 5)
        assert window.layout.busy == ["build"]  # the other goes on
        output.finish(second, "ok")
        app.wait_until(lambda: window.layout.busy == [], 5)


def test_what_ends_at_once_shows_no_ring():
    layout, late = SimpleNamespace(busy=[]), []
    rings = BusyRings(layout, late.append)  # its calls run when the test wants
    quick, long = Future(), Future()
    rings.follow("git", quick)
    rings.follow("build", long)
    quick.set_result(None)
    late.pop()()
    assert layout.busy == []
    time.sleep(QUICK_SECONDS + 0.2)
    while late:
        late.pop()()
    assert layout.busy == ["build"]
    long.set_exception(OSError())
    late.pop()()
    assert layout.busy == []


@needs_ring
def test_the_agents_ring_gives_way_to_a_question(window):
    _session(window)
    with prism.headless(window, timeout=20) as app:
        say = lambda event: _on_logic_thread(window, app, lambda: window._news._agent_said(1, event, 0.0))
        say(Prompted("go"))
        app.wait_until(lambda: window.layout.busy == ["agents"], 5)
        say(ApprovalAsk(4, "git.commit", {}))
        app.wait_until(lambda: window.layout.busy == [], 5)
        say(Answered(approval_key(4), "allowed"))
        app.wait_until(lambda: window.layout.busy == ["agents"], 5)
        say(TurnEnded("end_turn"))
        app.wait_until(lambda: window.layout.busy == [], 5)


@needs_ring
def test_a_ring_turns_on_the_git_panel_while_git_works(window):
    ends = threading.Event()
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._git._act(lambda: (ends.wait(10), "Pushed")))
        app.wait_until(lambda: window.layout.busy == ["git"], 5)
        ends.set()
        app.wait_until(lambda: window.layout.busy == [], 5)


def _session(window, busy=False):
    running = SimpleNamespace(spec=SimpleNamespace(name="claude"), busy=busy)
    window._news._running = lambda _id: running
    return running


def test_a_question_and_the_end_of_a_long_turn_are_told(window):
    news = window._news
    running = _session(window)
    with prism.headless(window, timeout=20) as app:
        say = lambda event, now: _on_logic_thread(window, app, lambda: news._agent_said(1, event, now))
        say(Prompted("go"), 0.0)
        say(ApprovalAsk(1, "git.commit", {}), 1.0)
        assert [told[:2] for told in news.desktop.told][-1][1] == "git.commit"
        running.busy = True  # a message waited: the agent goes on
        say(TurnEnded("end_turn"), 60.0)
        assert len(news.desktop.told) == 1
        running.busy = False
        say(Prompted("more"), 60.0)
        say(TurnEnded("end_turn"), 62.0)  # short: the dot is enough
        assert len(news.desktop.told) == 1
        app.wait_until(lambda: window.layout.news == ["agents"], 5)
        say(Prompted("more"), 60.0)
        say(TurnEnded("end_turn"), 90.0)
        assert news.desktop.told[-1][0].startswith("claude is done")
        say(TurnEnded("cancelled"), 200.0)
        assert len(news.desktop.told) == 2


def _error(path):
    where = Location(path, Range(Position(0, 0), Position(0, 1)))
    return Fact("diagnostic", where, "me", None, "bad", data={"severity": "error"})


def test_new_errors_in_another_file_mark_the_problems(window):
    with prism.headless(window, timeout=20) as app:
        window.open_file("a.py")
        app.wait_until(lambda: window.current_path == "a.py", 5)
        window.core.facts.replace_source("me", {"a.py": [_error("a.py")]})
        app.wait_until(lambda: "1 error" in window.problem_count.value, 5)
        assert window.layout.news == []  # its editor shows it
        window.core.facts.replace_source("me", {"b.py": [_error("b.py")]})
        app.wait_until(lambda: window.layout.news == ["problems"], 5)


def test_what_is_new_on_github_is_marked_and_told(folder, github, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.github_window._LOOK_SECONDS", 0.05)
    monkeypatch.setattr("candide.ui.github_window._LOOK_SOON_SECONDS", 0.05)
    Trust().trust(folder)
    window = build_window(open_workspace(folder))
    window._news.desktop = FakeDesktop()
    window._news.in_front = lambda: False
    try:
        with prism.headless(window, timeout=30) as app:
            app.wait_until(lambda: window._github._seen, 10)
            time.sleep(0.3)
            assert (window.layout.news, window._news.desktop.told) == ([], [])
            run = Run(6, "CI", "main", "abc", "fix", "pending", "")
            github.runs = lambda _hub=None: [run]
            github.issues = lambda _hub=None: [Issue(12, "Crash", "eve", (), ())]
            app.wait_until(lambda: window.layout.news == ["github"], 10)
            assert [told[1] for told in window._news.desktop.told] == ["#12 Crash"]
            app.wait_until(lambda: run in window._github._entries["CI runs"], 10)
            github.runs = lambda _hub=None: [Run(6, "CI", "main", "abc", "fix", "failing", "")]
            app.wait_until(lambda: len(window._news.desktop.told) == 2, 10)
            assert window._news.desktop.told[-1][1] == "CI failed on main: fix"
            github.newest_commit = lambda _hub=None: "f" * 40
            app.wait_until(lambda: "git" in window.layout.news, 10)
    finally:
        window.close()
