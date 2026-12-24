"""What failed here is given to an agent, from the panel that shows it, with a fake one."""

import prism
import pytest

from candide.core.commands import CALLER
from candide.ui.failures import what_failed
from test_app_agents import _on_logic_thread, _start_session, window  # noqa: F401  (fixture)

pytestmark = pytest.mark.timeout(60)


@pytest.mark.parametrize(
    "channel, command, what",
    [
        ("build", "ninja -C build", "The build failed"),
        ("build", "/usr/bin/cmake --build b", "The build failed"),
        ("build", "meson test -C build", "The tests failed"),
        ("build", "/opt/bin/ctest --output-junit x", "The tests failed"),
        ("build", "/usr/bin/uv pip install -e .", "The command failed"),
        ("tests", "python -m pytest", "The tests failed"),
        ("run", "python a.py", "The program failed"),
    ],
)
def test_what_failed(channel, command, what):
    assert what_failed(channel, command) == what


def _run(window, title, channel, tone, line="a.txt:1: error: \x1b[31mbad\x1b[0m"):  # noqa: F811
    output = window.core.output
    run = output.start(title, channel)
    output.write(run, [line])
    output.finish(run, "exited with code 1", tone)


def test_a_failure_offers_an_agent_until_the_next_run(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _run(window, "ninja -C b", "build", "error")
        app.wait_until(lambda: window.fl_build.value, 5)
        assert window.fl_build_text.value == "The build failed" and not window.fl_run.value and not window.fl_tests.value
        window.core.output.start("ninja -C b", "build")
        app.wait_until(lambda: not window.fl_build.value, 5)
        _run(window, "python -m pytest", "tests", "error")
        app.wait_until(lambda: window.fl_run.value and window.fl_tests.value, 5)
        _run(window, "python a.py", "run", "muted")
        app.wait_until(lambda: not window.fl_run.value, 5)
        assert window.fl_tests.value  # the tests still fail


def test_an_agents_own_failure_is_not_offered(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        caller = CALLER.set(1)
        try:
            _run(window, "ninja -C b", "build", "error")
        finally:
            CALLER.reset(caller)
        _run(window, "python a.py", "run", "error")
        app.wait_until(lambda: window.fl_run.value, 5)
        assert not window.fl_build.value


def _asked(window, app):  # noqa: F811
    _run(window, "ninja -C b", "build", "error")
    app.wait_until(lambda: window.fl_build.value, 5)
    window.fl_build_ask.value += 1
    app.wait_until(lambda: window.ag_popup.open, 5)


def test_the_user_reads_and_changes_what_the_agent_is_told(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _asked(window, app)
        assert window.ag_issue.value == "To repair: The build failed" and window.ag_place.value == "folder"
        assert "> $ ninja -C b" in window.ag_task.value and "> a.txt:1: error: bad" in window.ag_task.value
        window.ag_task.value = "only this"
        _start_session(window, app)
        app.wait_until(lambda: "only this" in window.ag_transcript.text, 10)
        assert "ninja" not in window.ag_transcript.text


def test_the_open_conversation_can_take_it(window):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _on_logic_thread(window, app, window._agents._plus)
        running = _start_session(window, app)
        app.wait_until(lambda: running.session is not None, 10)
        window.core.agents.set_auto(running.id, True)
        _asked(window, app)
        assert not window.ag_new_auto.value
        assert window.ag_agent.value.endswith("(goes on)") and "Fake" in window.ag_agent.options
        window.ag_task.value = "go on then"
        window.ag_start.value += 1
        app.wait_until(lambda: "go on then" in window.ag_transcript.text, 10)
        assert not running.session.auto  # as the popup said: what a program printed may ask for anything
        assert not window.ag_auto.value
        assert [each.id for each in window.core.agents.running()] == [running.id]
        _on_logic_thread(window, app, window._agents._plus)
        assert window.ag_agent.options == ["Fake"]
