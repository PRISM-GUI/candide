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



def test_configuring_again_is_offered_when_a_build_file_changed(tmp_path, monkeypatch):
    (tmp_path / "meson.build").write_text("project('p', 'cpp')\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    changed, ran = [], []
    call = window._meson.call
    monkeypatch.setattr(window._meson, "call", lambda action: list(changed) if action == "outdated" else call(action))
    monkeypatch.setattr(window, "_run_command", lambda command, /, **_given: ran.append(command))

    def told(*paths):
        _on_logic_thread(window, app, lambda: window._meson.files_changed(paths))
        return window.of_there.value and "changed after the build" in window.of_text.value

    try:
        with prism.headless(window, timeout=20) as app:
            assert not told("meson.build")
            changed.append("meson.build")
            assert not told("a.cpp")
            assert told("a.cpp", "meson.build") and window.of_text.value.startswith("meson.build changed")
            window.of_no.value += 1
            app.wait_until(lambda: "changed after" not in window.of_text.value or not window.of_there.value, 5)
            assert not told("meson.build")  # said no: not asked again for the same file
            changed.append("src/meson.build")
            assert told("src/meson.build") and "and 1 more" in window.of_text.value
            window.of_yes.value += 1
            app.wait_until(lambda: ran == ["meson.reconfigure"], 5)
            assert told("src/meson.build")
            changed.clear()
            assert not told("meson.build")
    finally:
        window.close()


def test_a_build_that_ran_out_of_memory_is_offered_with_fewer_files_at_once(window, monkeypatch):
    from candide.core import build_limit
    from candide.plugins.meson_jobs import RunResult

    monkeypatch.setattr(build_limit.machine, "memory", lambda: (1 << 40, 7 << 30))
    monkeypatch.setattr(build_limit.machine, "processors", lambda: 8)
    results = [RunResult("ninja", 1, False, 2.0, out_of_memory=True), RunResult("ninja", 0, False, 2.0)]
    ran = []
    run = window.core.commands.run

    def stand_in(name, /, **given):
        return (ran.append(window.core.settings.current.build_jobs) or results.pop(0)) if name == "meson.build" else run(name, **given)

    monkeypatch.setattr(window.core.commands, "run", stand_in)
    with prism.headless(window, timeout=20) as app:
        window._post(lambda: window._run_command("meson.build", worker=window.core.builder))
        app.wait_until(lambda: window.of_there.value and "memory ran out" in window.of_text.value, 5)
        assert window.of_yes.text == "Build again, 3 at once" and "the memory ran out" in window.status.value
        window.of_yes.value += 1
        app.wait_until(lambda: ran == [0, build_limit.BY_MEMORY] and "done" in window.status.value, 5)
        assert "memory" not in window.of_text.value or not window.of_there.value
