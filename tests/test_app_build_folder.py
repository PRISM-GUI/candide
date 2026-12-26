"""Building before there is a build folder: the form that makes one opens, and Enter is enough."""

import concurrent.futures

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from test_app_agents import _on_logic_thread

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def window(tmp_path):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    window = build_window(open_workspace(tmp_path))
    yield window
    window.close()


@pytest.mark.parametrize(
    "ask",
    [
        lambda w: w._build_chosen("Build"),
        lambda w: w._build_chosen("Build Target…"),
        lambda w: w._run_chosen("Run Target…"),
        lambda w: w._debug.show_targets(),
        lambda w: w._tests.run(),
    ],
)
def test_the_form_opens_when_there_is_nowhere_to_build(window, ask):
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: ask(window))
        assert window.setup_popup.open and not window.quick_open.open
        assert window.status.value == "Nothing is built yet: first choose how"


def test_enter_in_the_form_makes_the_folder(window, monkeypatch):
    ran = []
    made = concurrent.futures.Future()
    monkeypatch.setattr(window, "_run_command", lambda command, /, **given: ran.append((command, given.get("name"))) or made)
    with prism.headless(window, timeout=20) as app:
        app.press_keys(["Ctrl+B"])
        app.wait_until(lambda: window.setup_popup.open, 5)
        app.type_text("mine")  # the name is selected: typing replaces it
        app.press_keys(["Enter"])
        app.wait_until(lambda: ran == [("meson.setup", "mine")] and not window.setup_popup.open, 5)
        monkeypatch.setattr(window._meson, "model", lambda: object())
        made.set_result("done")
        app.wait_until(lambda: ran[1:] == [("meson.build", None)], 5)  # what was asked in the first place


def test_a_folder_asked_for_itself_or_that_failed_builds_nothing(window, monkeypatch):
    ran = []
    failed = concurrent.futures.Future()
    failed.set_result("meson failed")
    monkeypatch.setattr(window, "_run_command", lambda command, /, **_given: ran.append(command) or failed)
    with prism.headless(window, timeout=20) as app:
        _on_logic_thread(window, app, lambda: window._build_chosen("Build"))
        _on_logic_thread(window, app, window._meson._submit_setup)
        monkeypatch.setattr(window._meson, "model", lambda: object())
        _on_logic_thread(window, app, lambda: window._build_chosen("New Build Folder…"))
        _on_logic_thread(window, app, window._meson._submit_setup)
        _on_logic_thread(window, app, lambda: None)
        assert ran == ["meson.setup", "meson.setup"]


def test_setting_the_build_up_is_offered_until_it_is_done(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: window._offers.withdraw("welcome"))
            app.wait_until(lambda: window.of_there.value and "not set up yet" in window.of_text.value, 5)
            window.of_yes.value += 1
            app.wait_until(lambda: window.setup_popup.open, 5)
            monkeypatch.setattr(window._meson, "call", lambda _action: [tmp_path / "build"])
            window._post(window._meson.refresh)
            app.wait_until(lambda: not window.of_there.value, 5)
    finally:
        window.close()

