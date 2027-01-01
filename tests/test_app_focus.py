"""The keyboard goes where one types next, Enter is enough in a form, and what a run prints is seen."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.debugger import DebugState, Frame
from candide.core.output import OutputEvent
from candide.core.trust import Trust
from test_app_agents import FAKE_SPEC, _click, _echoed, _on_logic_thread, _start

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "1"\n')
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


@pytest.mark.parametrize(("item", "field"), [("Candide Console", "console_input"), ("Search", "se_query")])
def test_a_panel_one_types_in_takes_the_keyboard(window, item, field):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        _on_logic_thread(window, app, lambda: window._menu_bar._view_chosen(item))
        app.wait_until(lambda: window.layout.auto_open != "", 5)
        app.type_text("hello")
        app.wait_until(lambda: getattr(window, field).value == "hello", 5)
        assert window._documents["a.py"].text == "one = 1\n"


def _printed(window, app, channel, by_agent=False):
    start = OutputEvent(1, "start", title="t", channel=channel, by_agent=by_agent)
    _on_logic_thread(window, app, lambda: window._consoles._reveal(start))
    return window.layout.auto_open


@pytest.mark.parametrize(
    ("open_one", "channel", "by_agent", "then"),
    [
        ("problems", "run", False, "run"),
        ("problems", "build", False, "problems"),  # it shows the build's errors
        ("search", "build", False, "build"),
        ("files", "run", False, "run"),
        ("tests", "tests", False, "tests"),  # it follows them
        ("agents", "run", False, "agents"),
        ("problems", "run", True, "problems"),
        ("", "run", True, "run"),
    ],
)
def test_what_a_run_prints_takes_the_place_of_another_panel_below(window, open_one, channel, by_agent, then):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: setattr(window.layout, "auto_open", open_one))
        assert _printed(window, app, channel, by_agent) == then


def _stopped(window, app, frame, stop=1):
    _on_logic_thread(window, app, lambda: window._debug._apply(DebugState("starting")))
    _on_logic_thread(window, app, lambda: window._debug._apply(DebugState("paused", frames=(frame,), stop=stop, thread=1)))


def _docked(window, name):
    """The user dragged the panel into the dock: it is no longer folded on its side bar."""
    window.layout.auto_hidden = [entry for entry in window.layout.auto_hidden if entry["name"] != name]
    window.layout.value = {**window.layout.value, "panels": [*window.layout.value.get("panels", []), name]}


def test_the_run_panel_a_program_slid_out_goes_back_at_the_first_stop(window):
    """It covered the editor: the stop shows the file, and the Debug panel."""
    frame = Frame(1, "f", "a.py", 0, 1)
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._consoles._reveal(OutputEvent(1, "start", title="python a.py", channel="run")))
        assert window.layout.auto_open == "run"  # it slid over the files by itself
        _stopped(window, app, frame)
        assert window.layout.auto_open == "debug"


def test_the_run_panel_the_user_opened_or_docked_stays_at_a_stop(window):
    frame = Frame(1, "f", "a.py", 0, 1)
    with prism.headless(window, timeout=20) as app:
        _docked(window, "debug")  # the Debug panel a user dragged below the files
        _on_logic_thread(window, app, lambda: window._menu_bar._view_chosen("Run"))
        assert window.layout.auto_open == "run"
        _stopped(window, app, frame)
        assert window.layout.auto_open == "run"


def test_the_debug_panel_shows_at_the_first_stop_only(window):
    frame = Frame(1, "f", "a.py", 0, 1)

    def state(status, **more):
        return lambda: window._debug._apply(DebugState(status, **more))

    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, state("starting"))
        assert window.layout.auto_open == ""
        _on_logic_thread(window, app, state("paused", frames=(frame,), stop=1, thread=1))
        assert window.layout.auto_open == "debug"
        _on_logic_thread(window, app, lambda: setattr(window.layout, "auto_open", ""))
        _on_logic_thread(window, app, state("running"))
        _on_logic_thread(window, app, state("paused", frames=(frame,), stop=2, thread=1))
        assert window.layout.auto_open == ""


def test_enter_makes_the_python_environment(window, monkeypatch):
    made = []
    for module in ("candide.ui.python_window", "candide.plugins.python_envs"):  # a machine may have none
        monkeypatch.setattr(f"{module}.uv_program", lambda: "uv")
    monkeypatch.setattr(window._python, "_create", lambda: made.append(window._python._asked()["version"]))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, window._python.show)
        app.wait_until(lambda: window.py_popup.open, 30)
        _on_logic_thread(window, app, window.py_version.focus)
        app.type_text("3.13")
        app.press_keys(["Enter"])
        app.wait_until(lambda: made == ["3.13"], 10)


@pytest.fixture
def with_agent(tmp_path, monkeypatch):
    """A window with the fake agent to start."""
    monkeypatch.setattr("candide.agents.sessions.load_agents", lambda: [FAKE_SPEC])
    monkeypatch.setattr("candide.ui.agents_window.load_agents", lambda: [FAKE_SPEC])
    (tmp_path / "a.py").write_text("one = 1\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


def test_what_is_typed_after_an_agent_is_started_goes_to_it(with_agent):
    window = with_agent
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._open("a.py"))
        _on_logic_thread(window, app, lambda: window._menu_bar._view_chosen("Agents"))
        _click(window, app, window.ag_plus)
        _start(window, app)
        app.type_text("hello")
        app.wait_until(lambda: window.ag_prompt.value == "hello", 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: _echoed(window, "hello"), 10)
        assert window._documents["a.py"].text == "one = 1\n"


def test_enter_starts_the_agent_that_is_offered(with_agent):
    window = with_agent
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._menu_bar._view_chosen("Agents"))
        _click(window, app, window.ag_plus)
        app.wait_until(lambda: window.ag_popup.open and window.ag_agent.value, 5)
        app.press_keys(["Enter"])
        app.wait_until(lambda: not window.ag_popup.open and window._agents.sessions.running(), 10)


def test_enter_in_the_prompt_without_a_session_asks_which_agent_then_sends(with_agent):
    window = with_agent
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("  "))
        assert not window.ag_popup.open
        window.ag_prompt.value = "hello"
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("hello"))
        assert window.ag_popup.open and window.ag_prompt.value == "hello"
        _start(window, app)
        app.wait_until(lambda: _echoed(window, "hello") and window.ag_prompt.value == "", 10)


def test_cancelling_the_choice_sends_nothing_later(with_agent):
    window = with_agent
    with prism.headless(window, timeout=20) as app:
        window.ag_prompt.value = "hello"
        _on_logic_thread(window, app, lambda: window._agents._prompt_entered("hello"))
        _click(window, app, window.ag_cancel_new)
        _start(window, app)
        assert window.ag_prompt.value == "hello" and "hello" not in window.ag_transcript.text
