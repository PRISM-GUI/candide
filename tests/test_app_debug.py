import dataclasses
import json
import pathlib
import sys

import pytest

prism = pytest.importorskip("prism")

from candide import app as app_module
from candide.app import build_window
from candide.core import debug_adapters
from candide.core.core import open_workspace
from candide.core.languages import Debugger

FAKE = str(pathlib.Path(__file__).parent / "dap" / "fake_adapter.py")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "a.py").write_text("one = 1\ntwo = 2\nthree = 3\n", encoding="utf-8")
    return tmp_path


def _opened(project):
    window = build_window(open_workspace(project))
    window._open("a.py")
    return window


def test_a_breakpoint_set_elsewhere_shows_in_the_editor(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 2)

            app.wait_until(lambda: window._documents["a.py"].gutter_marks() == [(2, "breakpoint")], 5)
    finally:
        window.close()


def test_a_file_opened_later_shows_the_breakpoints_it_already_has(project):
    core = open_workspace(project)
    core.breakpoints.toggle("a.py", 0)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._open("a.py")

            app.wait_until(lambda: window._documents["a.py"].gutter_marks() == [(0, "breakpoint")], 5)
    finally:
        window.close()


def test_an_edit_that_moves_a_breakpoint_moves_it_in_the_model_too(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 1)
            document = window._documents["a.py"]
            app.wait_until(lambda: document.gutter_marks() == [(1, "breakpoint")], 5)

            document.replace((0, 0), (0, 0), "zero = 0\n")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [2], 5)
            assert document.gutter_marks() == [(2, "breakpoint")]
    finally:
        window.close()


def test_the_toggle_command_acts_on_the_caret_line(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window._documents["a.py"].set_caret(2, 0)
            app.wait_until(lambda: window._documents["a.py"].caret == (2, 0), 5)

            window.core.commands.run("window.toggle_breakpoint")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [2], 5)
    finally:
        window.close()


def _fake_debugger(core):
    fake = Debugger("fake", [sys.executable, FAKE], {"request": "launch", "program": "{path}"})
    languages = core.languages._languages
    index = next(i for i, each in enumerate(languages) if each.name == "python")
    languages[index] = dataclasses.replace(languages[index], debuggers=[fake])


@pytest.fixture
def long_project(project):
    (project / "long.py").write_text("".join(f"x{n} = {n}\n" for n in range(1, 101)), encoding="utf-8")
    return project


def _debugging(project):
    core = open_workspace(project)
    _fake_debugger(core)
    window = build_window(core)
    window._open("long.py")
    core.breakpoints.toggle("long.py", 1)
    return window


def _paused(window, app):
    app.wait_until(lambda: window.core.debugger.state.status == "paused", 10)
    app.wait_until(lambda: window._documents["long.py"].paused_line() is not None, 5)


def test_debug_file_stops_at_the_breakpoint_and_marks_the_paused_line(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)

            assert window._documents["long.py"].paused_line() == 1
            assert window.status.value == "Paused at long.py:2 (breakpoint)"
            assert window.debug_frames.to_list() == ["main  long.py:2", "<module>  long.py:99"]
    finally:
        window.close()


def test_choosing_another_frame_moves_the_paused_line_there(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)

            window.debug_frames.selected = 1

            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
    finally:
        window.close()


def test_the_stopped_frames_variables_are_listed_and_open_one_level_at_a_time(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)
            source = window.debug_vars_source
            app.wait_until(lambda: source.root_count() == 1, 5)
            locals_ = source.root_at(0)

            assert source.label(locals_) == "Locals"
            source.child_count(locals_)
            app.wait_until(lambda: source.child_count(locals_) == 2, 5)
            assert [source.label(source.child_at(locals_, i)) for i in range(2)] == ["x = 1", "point = Point"]
    finally:
        window.close()


def test_continuing_clears_the_paused_line_and_the_end_is_in_the_status(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)

            window._debug_chosen("Continue")

            app.wait_until(lambda: window.status.value == "Debug ended (code 0)", 10)
            assert window._documents["long.py"].paused_line() is None
            assert window.debug_frames.to_list() == []
            assert window.debug_vars_source.root_count() == 0
    finally:
        window.close()


def test_the_program_output_shows_in_the_run_panel(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)

            app.wait_until(lambda: "hello" in window.run_lines.to_list(), 5)
    finally:
        window.close()


def test_stop_from_the_menu_ends_the_session(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)

            window._run_chosen("Stop")

            app.wait_until(lambda: window.status.value == "stopped", 10)
            assert window.core.debugger.state.text == "Debug stopped"
            assert window._documents["long.py"].paused_line() is None
    finally:
        window.close()


def test_a_missing_python_debugger_is_offered_for_install_then_the_file_is_debugged(long_project, monkeypatch):
    installed = []
    available = []
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: bool(available))

    def install(requirement):
        installed.append(requirement)
        available.append(True)

    monkeypatch.setattr("candide.core.tools.install", install)
    core = open_workspace(long_project)
    window = build_window(core)
    window._open("long.py")
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            app.wait_until(lambda: window.quick_open.open, 10)
            assert window._choices is not None
            assert [label for label, _action in window._choices] == ["debugpy (not installed: install)"]

            window.quick_query.value = ""
            window.accept_quick_open()

            app.wait_until(lambda: installed == ["debugpy"], 10)
            app.wait_until(lambda: window.core.debugger.state.status != "idle", 10)
    finally:
        window.close()


def test_a_missing_system_debugger_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        window._offer_install(core.languages.get("cpp"), lambda: None)
        assert [label for label, _action in window._choices] == [
            "lldb-dap (not installed)",
            "gdb (not installed)",
        ]

        window._choices[0][1]()

        assert window.status.value == "lldb-dap is a system tool: install it with your package manager"
    finally:
        window.close()


def test_the_debug_menu_keys_clash_with_no_other_menu():
    others = [
        item["shortcut"]
        for menu in (app_module._EDIT_MENU, app_module._GO_MENU, app_module._BUILD_MENU, app_module._RUN_MENU)
        for item in menu
        if "shortcut" in item
    ]
    keys = {item["text"]: item["shortcut"] for item in app_module._DEBUG_MENU if "shortcut" in item}

    assert keys == {
        "Debug File": "Shift+F9",
        "Continue": "F9",
        "Step Over": "F8",
        "Step Into": "F7",
        "Step Out": "Shift+F8",
        "Toggle Breakpoint": "Ctrl+F8",
    }
    assert not set(keys.values()) & set(others)


def test_the_debug_commands_are_in_the_registry(tmp_path):
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        names = {info.name for info in core.commands.list()}
        assert {
            "debug.file", "debug.target", "debug.continue", "debug.step_over", "debug.step_into",
            "debug.step_out", "debug.pause", "debug.stop", "debug.toggle_breakpoint",
            "window.debug_file", "window.debug_target", "window.toggle_breakpoint", "window.stop",
        } <= names
    finally:
        window.close()


def test_the_toggle_command_without_arguments_acts_on_the_caret_line_of_the_shown_file(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window._documents["a.py"].set_caret(1, 0)
            app.wait_until(lambda: window._documents["a.py"].caret == (1, 0), 5)

            assert window.core.commands.run("debug.toggle_breakpoint") == "set"

            assert window.core.breakpoints.lines("a.py") == [1]
    finally:
        window.close()


@pytest.mark.parametrize("source", ["outside", "none"])
def test_a_frame_outside_the_workspace_or_without_a_source_shows_in_the_stack_and_opens_nothing(
    long_project, tmp_path_factory, monkeypatch, source
):
    outside = tmp_path_factory.mktemp("library") / "lib.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_DAP_SOURCE", str(outside) if source == "outside" else "none")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            app.wait_until(lambda: window.debug_frames.to_list() != [], 10)

            app.wait_until(lambda: window.debug_vars_source.root_count() == 1, 5)
            assert window.status.value.startswith("Paused")
            assert window._documents["long.py"].paused_line() is None
            assert len(window.debug_frames.to_list()) == 2

            window.debug_frames.selected = 1
            app.wait_until(lambda: window.debug_vars_source.root_count() == 1, 5)
    finally:
        window.close()


def test_a_version_5_layout_is_kept_and_the_debug_panel_still_shows(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    saved = {"panels": ["files", "problems", "run"], "active": 0, "vertical": False, "sizes": [], "parts": []}
    (candide_dir / "layout.json").write_text(
        json.dumps({"version": 5, "layout": saved}), encoding="utf-8"
    )
    window = build_window(open_workspace(tmp_path))
    try:
        assert window.layout.value == saved
        assert "Debug" in prism._texts(window)
    finally:
        window.close()
