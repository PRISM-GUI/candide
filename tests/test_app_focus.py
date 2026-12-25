"""The keyboard goes where one types next, Enter is enough in a form, and what a run prints is seen."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.debugger import DebugState, Frame
from candide.core.output import OutputEvent
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "p"\nversion = "1"\n')
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


@pytest.mark.parametrize(("item", "field"), [("Console", "console_input"), ("Search", "se_query")])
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
    monkeypatch.setattr(window._python, "_create", lambda: made.append(window._python._asked()["version"]))
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, window._python.show)
        app.wait_until(lambda: window.py_popup.open, 5)
        _on_logic_thread(window, app, window.py_version.focus)
        app.type_text("3.13")
        app.press_keys(["Enter"])
        app.wait_until(lambda: made == ["3.13"], 5)
