import concurrent.futures
import dataclasses
import json
import pathlib
import sys
import threading
import time
import types

import pytest

prism = pytest.importorskip("prism")

from conftest import menu_items
from candide.ui import debug_window
from candide.app import build_window
from candide.ui.kept_layout import LAYOUT_VERSION
from candide.ui import menus
from candide.core import debug_adapters
from candide.core.core import open_workspace
from candide.core.languages import Debugger
from candide.core.thread_waits import Wait
from candide.plugins.debug import NoDebugger

FAKE = str(pathlib.Path(__file__).parent / "dap" / "fake_adapter.py")


@pytest.fixture
def log(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("log") / "dap.log"
    monkeypatch.setenv("FAKE_DAP_LOG", str(path))
    return lambda: [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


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

            app.wait_until(lambda: _kinds(window._documents["a.py"]) == [(2, "breakpoint")], 5)
    finally:
        window.close()


def test_a_file_opened_later_shows_the_breakpoints_it_already_has(project):
    core = open_workspace(project)
    core.breakpoints.toggle("a.py", 0)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._open("a.py")

            app.wait_until(lambda: _kinds(window._documents["a.py"]) == [(0, "breakpoint")], 5)
    finally:
        window.close()


def test_an_edit_that_moves_a_breakpoint_moves_it_in_the_model_too(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 1)
            document = window._documents["a.py"]
            app.wait_until(lambda: _kinds(document) == [(1, "breakpoint")], 5)

            document.replace((0, 0), (0, 0), "zero = 0\n")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [2], 5)
            assert _kinds(document) == [(2, "breakpoint")]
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


def test_reloading_a_file_from_disk_keeps_its_breakpoints(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 1)
            app.wait_until(lambda: window._documents["a.py"].gutter_marks() != [], 5)

            window._reload("a.py", "one = 1\ntwo = 22\nthree = 3\n")

            app.wait_until(lambda: window._documents["a.py"].text.startswith("one = 1\ntwo = 22"), 5)
            assert window.core.breakpoints.lines("a.py") == [1]
    finally:
        window.close()


def test_the_editor_marks_carry_the_breakpoints_tags(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 1)
            document = window._documents["a.py"]

            app.wait_until(lambda: document.gutter_marks() != [], 5)

            assert document.gutter_marks() == [(1, "breakpoint", window.core.breakpoints.get("a.py", 1).id)]
    finally:
        window.close()


def test_an_edit_above_a_breakpoint_keeps_its_fields_through_its_tag(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.edit("a.py", 1, condition="two > 1")
            document = window._documents["a.py"]
            app.wait_until(lambda: document.gutter_marks() != [], 5)

            document.replace((0, 0), (0, 0), "zero = 0\n")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [2], 5)
            assert window.core.breakpoints.get("a.py", 2).condition == "two > 1"
    finally:
        window.close()


def test_deleting_a_whole_marked_line_drops_its_breakpoint_and_the_next_one_keeps_its_own(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.edit("a.py", 1, condition="two")
            window.core.breakpoints.edit("a.py", 2, condition="three")
            document = window._documents["a.py"]
            app.wait_until(lambda: len(document.gutter_marks()) == 2, 5)

            document.replace((1, 0), (2, 0), "")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [1], 5)
            assert window.core.breakpoints.get("a.py", 1).condition == "three"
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
            window._debug.debug_file()
            _paused(window, app)

            assert window._documents["long.py"].paused_line() == 1
            assert window.status.value == "Paused at long.py:2 (breakpoint)"
            assert _stack(window) == ["v MainThread", "    main  long.py:2", "    <module>  long.py:99"]
    finally:
        window.close()


def test_a_deadlock_is_said_in_the_status_bar_and_beside_the_thread(long_project, monkeypatch):
    window = _debugging(long_project)
    found = concurrent.futures.Future()
    monkeypatch.setattr(window.core.debugger, "waits", lambda: found)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            thread = window.core.debugger.state.thread

            found.set_result((Wait(thread, "lock", "journal", thread),))

            app.wait_until(lambda: window.status.value == "Deadlock: MainThread waits for journal, which it has itself", 5)
            assert _stack(window)[0] == "v MainThread: waits for journal, which it has itself (deadlock)"
    finally:
        window.close()


def test_choosing_another_frame_moves_the_paused_line_there(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            _pick(window, 2)

            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
    finally:
        window.close()


def test_the_stopped_frames_variables_are_listed_and_open_one_level_at_a_time(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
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


def test_a_value_shows_in_a_table_that_follows_the_steps(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            assert window._editor_menu_items()[0] == "Show Value as Table"
            window._post(lambda: window._file_pages.open_value("counter"))
            app.wait_until(lambda: window.current_file.value == "value:counter", 5)
            page = window._file_pages._pages["value:counter"]
            app.wait_until(lambda: "one value: 1" in page.note.value, 10)

            window._post(lambda: window._file_pages.open_value("point"))
            app.wait_until(lambda: window.current_file.value == "value:point", 5)
            point = window._file_pages._pages["value:point"]
            app.wait_until(lambda: point.note.value == "1 row, 2 columns", 10)
            assert point.first.value == "value"

            assert window.debug_vars.is_expanded(window.debug_vars_source.root_at(0))
            window._debug.chosen("Step Over")
            app.wait_until(lambda: "one value: 2" in page.note.value, 10)
            window._post(lambda: window.open_files.erase(window.open_files.to_list().index("value:counter")))
            app.wait_until(lambda: "value:counter" not in window._file_pages._pages, 5)
    finally:
        window.close()


def test_a_variable_is_shown_as_a_table_from_its_row(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            source = window.debug_vars_source
            app.wait_until(lambda: source.root_count() == 1, 5)
            source.child_count(source.root_at(0))
            app.wait_until(lambda: source.child_count(source.root_at(0)) == 2, 5)
            window._post(lambda: setattr(window.debug_vars, "selected", source.child_at(source.root_at(0), 1)))
            window._post(lambda: window._debug._variable_chosen("Add watch"))
            window._post(lambda: window._debug._variable_chosen("Show as Table"))
            app.wait_until(lambda: window.current_file.value == "value:point", 5)
            assert window.core.debugger.watches == ["point"]
    finally:
        window.close()


def test_continuing_clears_the_paused_line_and_the_end_is_in_the_status(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            window._debug.chosen("Continue")

            app.wait_until(lambda: window.status.value == "Debug ended (code 0)", 10)
            assert window._documents["long.py"].paused_line() is None
            assert _stack(window) == []
            assert window.debug_vars_source.root_count() == 0
    finally:
        window.close()


def test_the_bar_over_the_code_shows_while_debugging_and_its_buttons_act(long_project, log):
    window = _debugging(long_project)
    try:
        assert not window.debug_bar.value
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            assert (window.debug_bar.value, window.debug_paused.value, window.debug_running.value) == (True, True, False)

            window.debug_step_over.value += 1
            app.wait_until(lambda: "next" in [said.get("command") for said in log()], 5)
            _paused(window, app)

            window.debug_stop.value += 1
            app.wait_until(lambda: not window.debug_bar.value, 10)
            assert not window.debug_paused.value
    finally:
        window.close()


def test_the_bar_stops_the_debugged_program_only(long_project, monkeypatch):
    window = _debugging(long_project)
    ran = []
    monkeypatch.setattr(window, "_run_command", lambda name, **_more: ran.append(name))
    try:
        window._debug.chosen("Stop")
        assert ran == ["debug.stop"]
    finally:
        window.close()


def test_the_bar_names_the_keys_and_follows_them(project):
    window = _opened(project)
    try:
        window.debugging.value = window.debug_paused.value = window.debug_bar.value = True
        assert {"Continue (F9)", "Step Over (F8)", "Step Into (F7)", "Step Out (Shift+F8)", "Restart", f"Stop ({prism.shortcut_text('Ctrl+F2')})"} <= set(prism._tooltips(window))
        window._debug.set_keys({**window._keys, "debug.step_over": "F10"})
        assert "Step Over (F10)" in prism._tooltips(window)
    finally:
        window.close()


def test_the_bar_is_found_again_where_it_was_left(project):
    window = _opened(project)
    window.debug_bar.place = (0.25, 0.5)
    window.close()
    window = _opened(project)
    try:
        assert window.debug_bar.place == (0.25, 0.5)
    finally:
        window.close()


def test_the_program_output_shows_in_the_run_panel(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: "hello" in window.run_lines.text.splitlines(), 5)
    finally:
        window.close()


def test_stop_from_the_menu_ends_the_session(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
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
            window._debug.debug_file()
            app.wait_until(lambda: window.quick_open.open, 10)
            assert window._quick.choices is not None
            assert [label for label, _action in window._quick.choices] == ["debugpy (not installed: install)"]

            window.quick_query.value = ""
            window._quick.accept()

            app.wait_until(lambda: installed == ["debugpy"], 10)
            app.wait_until(lambda: window.core.debugger.state.status != "idle", 10)
    finally:
        window.close()


def test_a_missing_system_debugger_says_how_to_get_it(tmp_path, monkeypatch):
    monkeypatch.setattr(debug_adapters, "resolve", lambda _debugger: None)
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._debug._offer_install(core.languages.get("cpp"), lambda: None)
            app.wait_until(lambda: window._quick.choices is not None, 5)
            assert [label for label, _action in window._quick.choices] == [
                "lldb-dap (not installed)",
                *(["gdb (not installed)"] if sys.platform != "darwin" else []),  # never offered on a Mac
            ]

            window._quick.choices[0][1]()

            assert window.status.value == "lldb-dap is a system tool: install it with your package manager"
    finally:
        window.close()


def test_the_install_pick_list_is_probed_off_the_logic_thread(tmp_path, monkeypatch):
    probed = []
    real = debug_adapters.choices

    def choices(language):
        probed.append(threading.get_ident())
        return real(language)

    monkeypatch.setattr(debug_adapters, "choices", choices)
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            logic = []
            window._post(lambda: logic.append(threading.get_ident()))
            app.wait_until(lambda: logic, 5)

            window._post(lambda: window._debug._offer_install(core.languages.get("cpp"), lambda: None))
            app.wait_until(lambda: window._quick.choices is not None, 5)

            assert probed and probed[0] != logic[0]
    finally:
        window.close()


def test_the_install_offer_does_not_depend_on_the_wording_of_the_refusal(long_project, monkeypatch):
    monkeypatch.setattr(debug_adapters, "_imports", lambda python, module: False)
    monkeypatch.setattr(
        "candide.plugins.debug.not_installed", lambda language: NoDebugger(f"Aucun debogueur pour {language}")
    )
    core = open_workspace(long_project)
    window = build_window(core)
    window._open("long.py")
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()

            app.wait_until(lambda: window.quick_open.open, 10)
            assert [label for label, _action in window._quick.choices] == ["debugpy (not installed: install)"]
    finally:
        window.close()


def test_the_debug_menu_keys_clash_with_no_other_menu():
    others = [
        item.key
        for menu in (menus.EDIT_MENU, menus.VIEW_MENU, menus.GO_MENU, menus.BUILD_MENU, menus.RUN_MENU)
        for item in menus.flat(menu)
        if item.key
    ]
    keys = {item.text: item.key for item in menus.flat(menus.DEBUG_MENU) if item.key}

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


def test_a_frame_without_a_source_shows_in_the_stack_and_opens_nothing(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_SOURCE", "none")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            app.wait_until(lambda: _stack(window) != [], 10)

            app.wait_until(lambda: window.debug_vars_source.root_count() == 1, 5)
            assert window.status.value.startswith("Paused")
            assert window._documents["long.py"].paused_line() is None
            assert len(_stack(window)) == 3

            _pick(window, 2)
            app.wait_until(lambda: window.debug_vars_source.root_count() == 1, 5)
    finally:
        window.close()


@pytest.fixture
def library(long_project, tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("library") / "lib.py"
    path.write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    path.chmod(0o444)
    monkeypatch.setenv("FAKE_DAP_SOURCE", str(path))
    return path


def _in_library(window, app, library):
    window._debug.debug_file()
    app.wait_until(lambda: str(library) in window._documents, 10)
    app.wait_until(lambda: window._documents[str(library)].paused_line() is not None, 5)


def test_a_library_frame_opens_read_only_with_the_paused_line(long_project, library):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)

            key = str(library)
            assert window._documents[key].paused_line() == 1
            assert window.open_files.to_list()[-1] == key
            assert window._tab_title(key) == "lib.py (read-only)"
            assert window._tab_title("long.py") == "long.py"
            assert window._documents[key].language == "python"
    finally:
        window.close()


def test_a_library_document_is_not_a_project_file(long_project, library):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)

            assert window.core.documents.get(str(library)) is None
            window.quick_query.value = "lib"
            assert str(library) not in window.quick_results.to_list()
            window._save()  # the file is read-only on disk: a write would raise
            assert library.read_text(encoding="utf-8") == "x = 1\ny = 2\nz = 3\n"
            assert window._modified == set()
    finally:
        window.close()


@pytest.fixture
def venv_library(long_project, monkeypatch):
    folder = long_project / ".venv" / "lib" / "pkg"
    folder.mkdir(parents=True)
    (long_project / ".venv" / "pyvenv.cfg").write_text("", encoding="utf-8")
    path = folder / "api.py"
    path.write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    monkeypatch.setenv("FAKE_DAP_SOURCE", str(path))
    return "/".join((".venv", "lib", "pkg", "api.py"))


def test_a_frame_in_a_virtualenv_of_the_workspace_opens_read_only_too(long_project, venv_library):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            app.wait_until(lambda: venv_library in window._documents, 10)
            app.wait_until(lambda: window._documents[venv_library].paused_line() is not None, 5)

            assert venv_library in window._library
            assert window._tab_title(venv_library) == "api.py (read-only)"
            assert window.core.documents.get(venv_library) is None
            window._save()
            assert window._modified == set()
    finally:
        window.close()


def test_running_or_debugging_a_library_tab_is_refused(long_project, library):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)
            stop = window.core.debugger.state

            window._runs.file()
            assert window.status.value == "lib.py is a library file: it is not run"
            window._debug.debug_file()
            assert window.status.value == "lib.py is a library file: it is not debugged"
            assert window.core.debugger.state is stop
    finally:
        window.close()


def test_a_refused_step_keeps_the_frame_the_user_chose(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "next")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            _pick(window, 2)
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
            shown = []
            original = window._debug._show_frame
            window._debug._show_frame = lambda frame: (shown.append(frame.id), original(frame))[1]

            window.core.commands.run("debug.step_over")

            app.wait_until(lambda: window.status.value == "Step over failed: refused", 10)
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
            assert _picked(window) == 2
            assert 1000 not in shown
    finally:
        window.close()


def test_a_message_while_paused_does_not_open_the_frame_again(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "setBreakpoints")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            shown = []
            original = window._debug._show_frame
            window._debug._show_frame = lambda frame: (shown.append(frame.id), original(frame))[1]

            window.core.breakpoints.toggle("long.py", 5)

            app.wait_until(lambda: window.status.value.startswith("Breakpoints of long.py refused"), 5)
            assert shown == []
    finally:
        window.close()


def test_an_install_pick_list_that_cannot_be_made_says_so(tmp_path, monkeypatch):
    def broken(language):
        raise OSError("no python")

    monkeypatch.setattr(debug_adapters, "choices", broken)
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._debug._offer_install(core.languages.get("cpp"), lambda: None)

            app.wait_until(lambda: "no python" in window.status.value, 5)
    finally:
        window.close()


class _Probe:
    """Stands in for the view builder: records how the editor is built."""

    def __init__(self):
        self.editors = []

    def vstack(self, children):
        children()

    def code_editor(self, document, **options):
        self.editors.append(options)

    def context_menu(self, _menu):
        pass


def test_a_library_editor_is_built_read_only_and_the_project_one_is_not(long_project, library):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)

            library_view, project_view = _Probe(), _Probe()
            window._build_document(library_view, str(library))
            window._build_document(project_view, "long.py")

            assert library_view.editors == [{"read_only": True}]
            assert len(project_view.editors) == 1 and "read_only" not in project_view.editors[0]
    finally:
        window.close()


def test_a_breakpoint_set_in_a_library_file_is_sent_and_shown(long_project, library, log):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)
            document = window._documents[str(library)]

            window.core.breakpoints.toggle(str(library), 2)

            app.wait_until(lambda: _kinds(document) == [(2, "breakpoint")], 5)
            app.wait_until(
                lambda: any(
                    each["command"] == "setBreakpoints"
                    and each["arguments"]["source"]["path"] == str(library)
                    and each["arguments"]["breakpoints"] == [{"line": 3}]
                    for each in log()
                ),
                5,
            )
    finally:
        window.close()


def test_a_current_version_layout_is_kept_and_the_debug_panel_still_shows(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    candide_dir = tmp_path / ".candide"
    candide_dir.mkdir()
    saved = {"panels": ["files", "problems", "run"], "active": 0, "vertical": False, "sizes": [], "parts": []}
    (candide_dir / "layout.kept").write_text(
        json.dumps({"version": LAYOUT_VERSION, "layout": saved}), encoding="utf-8"
    )
    window = build_window(open_workspace(tmp_path))
    try:
        docked = window.layout.value["panels"]
        assert docked[:3] == saved["panels"] and "debug" in docked
        assert "Debug" in prism._texts(window)
    finally:
        window.close()


class _Recording(dict):
    """The window's editors, noting which thread looks at one."""

    def __init__(self, *args):
        super().__init__(*args)
        self.threads = []

    def __getitem__(self, key):
        self.threads.append(threading.get_ident())
        return super().__getitem__(key)


def test_the_caret_line_is_read_on_the_logic_thread_whoever_asks(project):
    window = build_window(open_workspace(project))
    try:
        with prism.headless(window, timeout=20) as app:
            logic = []
            window._post(lambda: logic.append(threading.get_ident()))
            app.wait_until(lambda: logic, 5)
            window._path = "a.py"
            window._documents = _Recording({"a.py": types.SimpleNamespace(caret=(2, 0))})

            with concurrent.futures.ThreadPoolExecutor(1) as other:
                asked = other.submit(window.core.current_line).result(10)

            assert asked == ("a.py", 2)
            assert window._documents.threads == logic
    finally:
        window.close()


def test_a_message_while_paused_keeps_the_frame_the_user_chose(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "setBreakpoints")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            _pick(window, 2)
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)

            window.core.breakpoints.toggle("long.py", 5)

            app.wait_until(lambda: window.status.value.startswith("Breakpoints of long.py refused"), 5)
            assert _picked(window) == 2
            assert window._documents["long.py"].paused_line() == 98
    finally:
        window.close()


PROG = "def main():\n    x = 5\n    y = point.y + x\n    return boom\nmain()\n"
Y_LINE = "    y = point.y + x"


@pytest.fixture
def prog_project(project, monkeypatch):
    (project / "prog.py").write_text(PROG, encoding="utf-8")
    monkeypatch.setenv("FAKE_DAP_OUTER_LINE", "5")
    return project


def _debugging_prog(project):
    core = open_workspace(project)
    _fake_debugger(core)
    window = build_window(core)
    window._open("prog.py")
    core.breakpoints.toggle("prog.py", 2)
    return window


def _paused_prog(window, app):
    window._debug.debug_file()
    app.wait_until(lambda: window.core.debugger.state.status == "paused", 10)
    app.wait_until(lambda: window._documents["prog.py"].paused_line() is not None, 5)


def _in_the_debug_console(app, window, *lines):
    """The keyboard in the console's line, and `lines` entered."""

    def there():
        window._reveal_panel("debug_console")
        window.debug_console_input.focus()

    _on_logic_thread(app, window, there)
    for line in lines:
        app.type_text(line)
        app.press_keys("Enter")


def _on_logic_thread(app, window, ask):
    answers = []
    window._post(lambda: answers.append(ask()))
    app.wait_until(lambda: answers, 5)
    return answers[0]


def _hovered(app, window, name, line, column):
    return _on_logic_thread(app, window, lambda: window._hover(name, line, column))


def _evaluations(log, context):
    return [r["arguments"] for r in log() if r["command"] == "evaluate" and r["arguments"]["context"] == context]


def test_hovering_a_name_while_paused_shows_its_value_and_type(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            app.wait_until(lambda: _hovered(app, window, "prog.py", 2, Y_LINE.rindex("x")), 10)

            assert _hovered(app, window, "prog.py", 2, Y_LINE.rindex("x")).startswith("`x = 1` (int)")
    finally:
        window.close()


def test_hovering_a_dotted_name_evaluates_the_whole_chain_up_to_the_hovered_part(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            at = Y_LINE.index("point.y") + len("point.")

            app.wait_until(lambda: _hovered(app, window, "prog.py", 2, at), 10)

            assert _hovered(app, window, "prog.py", 2, at).startswith("`point.y = 2` (int)")
            assert {"expression": "point.y", "frameId": 1000, "context": "hover"} in _evaluations(log, "hover")
    finally:
        window.close()


def test_hovering_once_the_program_ran_on_asks_the_adapter_for_nothing(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window._debug.chosen("Continue")
            app.wait_until(lambda: window.core.debugger.state.status == "ended", 10)

            hovered = _hovered(app, window, "prog.py", 2, Y_LINE.rindex("x"))

            assert not (hovered or "").startswith("`")
            assert _evaluations(log, "hover") == []
    finally:
        window.close()


def test_hovering_before_any_debug_session_shows_no_value_and_asks_the_adapter_for_nothing(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            hovered = _hovered(app, window, "prog.py", 2, Y_LINE.rindex("x"))

            assert not (hovered or "").startswith("`")
            assert _evaluations(log, "hover") == []
    finally:
        window.close()


def test_hovering_another_file_while_paused_shows_nothing_extra(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._open("a.py")
            window._open("prog.py")
            _paused_prog(window, app)

            assert not (_hovered(app, window, "a.py", 0, 0) or "").startswith("`")
            assert _evaluations(log, "hover") == []
    finally:
        window.close()


def test_a_hover_whose_evaluation_fails_shows_nothing_extra(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            _hovered(app, window, "prog.py", 3, len("    return b"))
            app.wait_until(lambda: _evaluations(log, "hover"), 10)

            assert _evaluations(log, "hover")[0]["expression"] == "boom"
            assert not (_hovered(app, window, "prog.py", 3, len("    return b")) or "").startswith("`")
    finally:
        window.close()


def test_the_paused_function_shows_its_locals_after_the_lines_that_name_them(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            assert window._debug.inline_notes["prog.py"] == [(1, "x = 1"), (2, "point = Point, x = 1")]
    finally:
        window.close()


def test_continuing_clears_the_inline_values(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            window._debug.chosen("Continue")

            app.wait_until(lambda: not window._debug.inline_notes.get("prog.py"), 10)
    finally:
        window.close()


def test_picking_another_frame_shows_that_frames_values(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            _pick(window, 2)

            app.wait_until(lambda: window._debug.inline_notes.get("prog.py") == [(1, "x = 100"), (2, "x = 100")], 10)
    finally:
        window.close()


def test_the_toggle_command_hides_and_shows_the_inline_values(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            window.core.commands.run("debug.toggle_inline_values")
            app.wait_until(lambda: not window._debug.inline_notes.get("prog.py"), 10)

            window.core.commands.run("debug.toggle_inline_values")
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)
    finally:
        window.close()


def test_the_console_evaluates_in_the_selected_frame_and_shows_the_result(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            window._debug._console_submit("x + 1")
            app.wait_until(lambda: window.debug_console_lines.text == "> x + 1\n2", 10)

            _pick(window, 2)
            app.wait_until(lambda: window.core.debugger.frame_id == 1001, 5)
            window._debug._console_submit("x")
            app.wait_until(lambda: window.debug_console_lines.text.endswith("\n100"), 10)
            assert {"expression": "x", "frameId": 1001, "context": "repl"} in _evaluations(log, "repl")
    finally:
        window.close()


def test_the_console_shows_an_error_as_a_marked_line(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            window._debug._console_submit("boom")

            app.wait_until(
                lambda: window.debug_console_lines.text
                == "> boom\nNameError: name 'boom' is not defined",
                10,
            )
    finally:
        window.close()


def test_the_console_refuses_while_nothing_is_paused_and_is_enabled_only_when_paused(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            assert window.debug_paused.value is False
            window._debug._console_submit("x")
            assert window.debug_console_lines.text == "> x\nNot paused"

            _paused_prog(window, app)
            app.wait_until(lambda: window.debug_paused.value is True, 5)

            window._debug.chosen("Continue")
            app.wait_until(lambda: window.debug_paused.value is False, 10)
    finally:
        window.close()


def test_up_and_down_recall_the_console_history(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            _in_the_debug_console(app, window, "x", "point")
            app.wait_until(lambda: len(window.debug_console_lines.text.splitlines()) == 4, 10)

            app.press_keys("Up")
            assert window.debug_console_input.value == "point"
            app.press_keys("Up")
            assert window.debug_console_input.value == "x"
            app.press_keys("Down")
            assert window.debug_console_input.value == "point"
    finally:
        window.close()


def _watch_labels(window):
    source = window.debug_watches_source
    return [source.label(source.root_at(index)) for index in range(source.root_count())]


def test_a_watch_is_evaluated_at_every_stop(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            window.core.commands.run("debug.add_watch", expression="counter")
            app.wait_until(lambda: _watch_labels(window) == ["counter = 1"], 10)

            window._debug.chosen("Step Over")
            app.wait_until(lambda: _watch_labels(window) == ["counter = 2"], 10)
    finally:
        window.close()


def test_a_watch_added_before_debugging_is_evaluated_at_the_first_stop(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window.core.commands.run("debug.add_watch", expression="counter")
            _on_logic_thread(app, window, lambda: None)

            _paused_prog(window, app)

            app.wait_until(lambda: _watch_labels(window) == ["counter = 1"], 10)
    finally:
        window.close()


def test_a_watch_with_a_reference_expands_into_its_variables(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.core.commands.run("debug.add_watch", expression="point")
            source = window.debug_watches_source
            app.wait_until(lambda: _watch_labels(window) == ["point = Point"], 10)
            node = source.root_at(0)

            source.child_count(node)
            app.wait_until(lambda: source.child_count(node) == 1, 5)

            assert source.label(source.child_at(node, 0)) == "y = 2"
    finally:
        window.close()


def test_a_watch_typed_in_the_panel_is_added_and_the_field_cleared(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.watch_input.value = "x"

            window._debug._watch_submit("x")

            app.wait_until(lambda: _watch_labels(window) == ["x = 1"], 10)
            assert window.core.debugger.watches == ["x"]
            assert window.watch_input.value == ""
    finally:
        window.close()


def test_the_menu_removes_the_selected_watch(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.core.commands.run("debug.add_watch", expression="x")
            window.core.commands.run("debug.add_watch", expression="point")
            app.wait_until(lambda: _watch_labels(window) == ["x = 1", "point = Point"], 10)
            window.debug_watches.selected = window.debug_watches_source.root_at(0)

            window._debug._watches_chosen("Remove watch")

            app.wait_until(lambda: _watch_labels(window) == ["point = Point"], 10)
            assert window.core.debugger.watches == ["point"]
    finally:
        window.close()


def test_the_debug_console_and_watch_commands_are_in_the_registry(tmp_path):
    (tmp_path / "a.py").write_text("")
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        names = {info.name for info in core.commands.list()}
        assert {
            "debug.evaluate", "debug.add_watch", "debug.remove_watch", "debug.toggle_inline_values"
        } <= names
        assert ("debug_console", "Debug Console") in [(name, title) for name, title, *_ in core.panels.dock_panels()]
    finally:
        window.close()


@pytest.fixture
def gate(tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("gate") / "open"
    monkeypatch.setenv("FAKE_DAP_GATE", str(path))
    return path


def _released(window, app, gate, log):
    """Opens the gate, and returns once the held reply has been handled on the logic thread."""
    gate.write_text("")
    app.wait_until(lambda: any(r["command"] == "released" for r in log()), 10)
    window.core.debugger.scopes(1000).result(10)  # answered after the held reply: the reader saw it first
    _on_logic_thread(app, window, lambda: None)


def _resume(window, app):
    window._debug.chosen("Continue")
    app.wait_until(lambda: window.core.debugger.state.status == "running", 10)
    app.wait_until(lambda: window._debug._shown_frame is None, 10)


def _step(window, app):
    window._debug.chosen("Step Over")
    app.wait_until(lambda: window.core.debugger.state.stop == 2 and window._debug._shown_frame is not None, 10)


def _pick_other_frame(window, app):
    _pick(window, 2)
    app.wait_until(lambda: window._debug._shown_frame is not None and window._debug._shown_frame.id == 1001, 10)


_MOVES = [("resume", _resume), ("step", _step), ("frame", _pick_other_frame)]


@pytest.mark.parametrize("name, move", _MOVES, ids=[name for name, _ in _MOVES])
def test_a_hover_value_that_arrives_after_the_program_moved_on_is_dropped(
    prog_project, log, gate, monkeypatch, name, move
):
    monkeypatch.setenv("FAKE_DAP_STAY", "1")
    monkeypatch.setenv("FAKE_DAP_GATED", "evaluate")
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=30) as app:
            _paused_prog(window, app)
            _hovered(app, window, "prog.py", 2, Y_LINE.rindex("x"))

            move(window, app)
            _released(window, app, gate, log)

            assert window._debug._values._answers == {}
    finally:
        window.close()


def _watched_failures(window) -> list:
    """What the window's handler of the inline values raised: a posted call's failure is not seen."""
    failures, handler = [], window._debug._inline_read

    def watching(*arguments):
        try:
            handler(*arguments)
        except Exception as error:
            failures.append(error)
            raise

    window._debug._inline_read = watching
    return failures


@pytest.mark.parametrize(
    "name, move, notes",
    [
        ("resume", _resume, []),
        ("step", _step, [(1, "x = 2"), (2, "point = Point, x = 2")]),
        ("frame", _pick_other_frame, [(1, "x = 100"), (2, "x = 100")]),
    ],
    ids=["resume", "step", "frame"],
)
def test_inline_values_that_arrive_after_the_program_moved_on_are_dropped(
    prog_project, log, gate, monkeypatch, name, move, notes
):
    monkeypatch.setenv("FAKE_DAP_STAY", "1")
    monkeypatch.setenv("FAKE_DAP_GATED", "variables")
    window = _debugging_prog(prog_project)
    failures = _watched_failures(window)
    try:
        with prism.headless(window, timeout=30) as app:
            _paused_prog(window, app)
            move(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py", []) == notes, 10)

            _released(window, app, gate, log)

            assert window._debug.inline_notes.get("prog.py", []) == notes
            assert failures == []
    finally:
        window.close()


def test_a_console_evaluate_refreshes_the_hover_the_inline_values_and_the_watches(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.core.commands.run("debug.add_watch", expression="x")
            app.wait_until(lambda: _watch_labels(window) == ["x = 1"], 10)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)
            at = Y_LINE.rindex("x")
            app.wait_until(lambda: _hovered(app, window, "prog.py", 2, at), 10)

            window._debug._console_submit("x = 10")

            app.wait_until(lambda: _watch_labels(window) == ["x = 10"], 10)
            app.wait_until(
                lambda: window._debug.inline_notes.get("prog.py") == [(1, "x = 10"), (2, "point = Point, x = 10")], 10
            )
            app.wait_until(lambda: (_hovered(app, window, "prog.py", 2, at) or "").startswith("`x = 10`"), 10)
    finally:
        window.close()


def test_starting_a_step_clears_the_inline_values(prog_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_HOLD", "1")
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            window._debug.chosen("Step Over")

            app.wait_until(lambda: not window._debug.inline_notes.get("prog.py"), 10)
            assert window.core.debugger.state.status == "running"
    finally:
        window.close()


def test_the_end_of_the_session_clears_the_inline_values(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)

            window._run_chosen("Stop")

            app.wait_until(lambda: window.core.debugger.state.status == "ended", 10)
            # The window clears its notes on its own thread, a moment after the debugger ends.
            app.wait_until(lambda: not window._debug.inline_notes.get("prog.py"), 10)
    finally:
        window.close()


def test_a_failing_watch_shows_its_error_and_stays_listed(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)

            window.core.commands.run("debug.add_watch", expression="boom")

            app.wait_until(lambda: _watch_labels(window) == ["boom: NameError: name 'boom' is not defined"], 10)
    finally:
        window.close()


def test_picking_another_frame_evaluates_the_watches_in_it(prog_project, log):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.core.commands.run("debug.add_watch", expression="x")
            app.wait_until(lambda: _watch_labels(window) == ["x = 1"], 10)

            _pick(window, 2)

            app.wait_until(lambda: _watch_labels(window) == ["x = 100"], 10)
            assert {"expression": "x", "frameId": 1001, "context": "watch"} in _evaluations(log, "watch")
    finally:
        window.close()


def test_down_after_up_brings_back_the_line_being_typed(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            _in_the_debug_console(app, window, "x")
            app.type_text("dra")

            app.press_keys("Up")
            assert window.debug_console_input.value == "x"
            app.press_keys("Down")

            assert window.debug_console_input.value == "dra"
    finally:
        window.close()


def test_a_state_published_again_for_a_frame_without_a_source_does_not_redo_the_frame(
    prog_project, log, monkeypatch
):
    monkeypatch.setenv("FAKE_DAP_SOURCE", "none")
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            app.wait_until(lambda: window.core.debugger.state.status == "paused", 10)
            app.wait_until(lambda: window._debug._shown_frame is not None, 10)
            # The frame is set before its values refresh: a watch added in between would be
            # evaluated by that refresh and again by its own.
            _on_logic_thread(app, window, lambda: None)
            window.core.commands.run("debug.add_watch", expression="x")
            app.wait_until(lambda: len(_evaluations(log, "watch")) == 1, 10)

            window.core.debugger.publish(window.core.debugger.state)
            _on_logic_thread(app, window, lambda: None)
            _on_logic_thread(app, window, lambda: None)

            assert len(_evaluations(log, "watch")) == 1
    finally:
        window.close()


def _kinds(document):
    return [(block, kind) for block, kind, _tag in document.gutter_marks()]


def _mark_kinds(window, path="a.py"):
    return _kinds(window._documents[path])


@pytest.mark.parametrize(
    ("fields", "kind"),
    [
        ({"condition": "x"}, "breakpoint-conditional"),
        ({"hit_condition": ">= 2"}, "breakpoint-conditional"),
        ({"log_message": "x"}, "logpoint"),
        ({"enabled": False}, "breakpoint-disabled"),
    ],
)
def test_a_breakpoint_with_something_set_shows_its_own_kind_of_dot(project, fields, kind):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.edit("a.py", 2, **fields)

            app.wait_until(lambda: _mark_kinds(window) == [(2, kind)], 5)
    finally:
        window.close()


def test_a_file_opened_later_shows_the_kinds_the_breakpoints_already_have(project):
    core = open_workspace(project)
    core.breakpoints.edit("a.py", 0, log_message="x")
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._open("a.py")

            app.wait_until(lambda: _mark_kinds(window) == [(0, "logpoint")], 5)
    finally:
        window.close()


def test_an_edit_that_moves_a_conditional_breakpoint_keeps_its_condition(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.edit("a.py", 1, condition="x")
            document = window._documents["a.py"]
            app.wait_until(lambda: _mark_kinds(window) == [(1, "breakpoint-conditional")], 5)

            document.replace((0, 0), (0, 0), "zero = 0\n")

            app.wait_until(lambda: window.core.breakpoints.lines("a.py") == [2], 5)
            assert window.core.breakpoints.get("a.py", 2).condition == "x"
            assert _mark_kinds(window) == [(2, "breakpoint-conditional")]
    finally:
        window.close()


def test_the_gutter_hover_over_a_dot_shows_its_condition_and_its_message(project):
    window = _opened(project)
    try:
        window.core.breakpoints.edit("a.py", 1, condition="two == 2")
        window.core.breakpoints.edit("a.py", 2, log_message="three is {three}")
        window.core.breakpoints.apply_results("a.py", [(2, False, None, "no code here")])

        assert "two == 2" in window._gutter_hover("a.py", 1)
        assert "three is {three}" in window._gutter_hover("a.py", 2)
        assert "no code here" in window._gutter_hover("a.py", 2)
        assert window._gutter_hover("a.py", 0) is None
    finally:
        window.close()


def test_a_saved_line_past_the_end_is_brought_back_when_the_file_is_opened(project):
    core = open_workspace(project)
    core.breakpoints.restore({"a.py": [{"line": 50, "condition": "x"}]})
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._open("a.py")

            app.wait_until(lambda: core.breakpoints.lines("a.py") == [3], 5)
            assert core.breakpoints.get("a.py", 3).condition == "x"
            app.wait_until(lambda: _mark_kinds(window) == [(3, "breakpoint-conditional")], 5)
    finally:
        window.close()


def _caret_at(window, app, line):
    window._documents["a.py"].set_caret(line, 0)
    app.wait_until(lambda: window._documents["a.py"].caret == (line, 0), 5)


@pytest.mark.parametrize(
    ("command", "title", "field"),
    [
        ("window.edit_breakpoint", "Condition", "condition"),
        ("window.edit_hit_count", "Hit count", "hit_condition"),
        ("window.add_logpoint", "Log message", "log_message"),
    ],
)
def test_the_breakpoint_commands_ask_for_a_text_and_set_it_on_the_caret_line(project, command, title, field):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            _caret_at(window, app, 1)

            window.core.commands.run(command)
            app.wait_until(lambda: window.breakpoint_popup.open, 5)
            assert window.breakpoint_title.value == title
            assert window.breakpoint_text.value == ""
            window._post(lambda: window._debug._breakpoint_submitted("some text"))

            app.wait_until(lambda: window.core.breakpoints.get("a.py", 1) is not None, 5)
            assert getattr(window.core.breakpoints.get("a.py", 1), field) == "some text"
            assert not window.breakpoint_popup.open
    finally:
        window.close()


def test_the_prompt_starts_with_what_the_breakpoint_holds_and_an_empty_answer_clears_it(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.edit("a.py", 1, condition="two == 2")
            _caret_at(window, app, 1)

            window.core.commands.run("window.edit_breakpoint")
            app.wait_until(lambda: window.breakpoint_popup.open, 5)
            assert window.breakpoint_text.value == "two == 2"
            window._post(lambda: window._debug._breakpoint_submitted("  "))

            app.wait_until(lambda: window.core.breakpoints.get("a.py", 1).condition == "", 5)
    finally:
        window.close()


def test_the_debug_menu_offers_the_breakpoint_commands():
    texts = [item.text for item in menus.flat(menus.DEBUG_MENU)]
    assert {"Edit Breakpoint…", "Hit Count…", "Add Log Point…", "Toggle Breakpoint Enabled"} <= set(texts)


def test_the_menu_toggles_a_breakpoint_on_or_off(project):
    window = _opened(project)
    try:
        with prism.headless(window, timeout=10) as app:
            window.core.breakpoints.toggle("a.py", 1)
            _caret_at(window, app, 1)

            window._debug.chosen("Toggle Breakpoint Enabled")

            app.wait_until(lambda: _mark_kinds(window) == [(1, "breakpoint-disabled")], 5)
    finally:
        window.close()


def test_the_breakpoint_commands_are_in_the_registry(tmp_path):
    core = open_workspace(tmp_path)
    window = build_window(core)
    try:
        names = {info.name for info in core.commands.list()}
        assert {
            "debug.edit_breakpoint", "debug.add_logpoint", "debug.toggle_breakpoint_enabled",
            "window.edit_breakpoint", "window.edit_hit_count", "window.add_logpoint",
        } <= names
    finally:
        window.close()


def test_a_breakpoint_the_adapter_moved_moves_its_dot(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_MOVE", "2:4")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: _mark_kinds(window, "long.py") == [(3, "breakpoint")], 5)
    finally:
        window.close()


def test_an_unverified_breakpoint_shows_disabled_with_the_message_in_the_hover(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_UNVERIFIED", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: _mark_kinds(window, "long.py") == [(1, "breakpoint-disabled")], 5)
            assert "no code on this line" in window._gutter_hover("long.py", 1)
    finally:
        window.close()


def test_a_breakpoint_event_turns_a_pending_dot_into_a_plain_one(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_LATE_VERIFY", "1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: _mark_kinds(window, "long.py") == [(1, "breakpoint")], 5)
    finally:
        window.close()


def test_a_condition_set_while_debugging_reaches_the_adapter(long_project, monkeypatch, log):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsConditionalBreakpoints")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            window.core.commands.run("debug.edit_breakpoint", path="long.py", line=1, condition="x1 == 1")

            sent = lambda: [r["arguments"]["breakpoints"] for r in log() if r["command"] == "setBreakpoints"]
            app.wait_until(lambda: len(sent()) == 2, 10)
            assert sent()[-1] == [{"line": 2, "condition": "x1 == 1"}]
    finally:
        window.close()


def test_the_log_point_output_shows_in_the_run_panel(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CONSOLE", "x1 is 1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: "x1 is 1" in window.run_lines.text.splitlines(), 5)
    finally:
        window.close()


def _flat(window):
    """The call stack's visible rows in order, as (node, text): an open thread is marked "v",
    a closed one ">", and its frames are indented below it."""
    while True:
        try:
            return _rows_now(window)
        except (KeyError, IndexError):  # the window replaced them while this thread read them
            time.sleep(0.01)


def _rows_now(window):
    source, tree = window.debug_stack_source, window.debug_stack
    rows = []
    for index in range(source.root_count()):
        thread = source.root_at(index)
        opened = tree.is_expanded(thread)
        rows.append((thread, ("v " if opened else "> ") + source.label(thread)))
        children = range(source.child_count(thread)) if opened else ()
        rows.extend((source.child_at(thread, each), "    " + source.label(source.child_at(thread, each))) for each in children)
    return rows


def _stack(window):
    return [text for _node, text in _flat(window)]


def _pick(window, row):
    window.debug_stack.selected = _flat(window)[row][0]


def _picked(window):
    nodes = [node for node, _text in _flat(window)]
    selected = window.debug_stack.selected
    return nodes.index(selected) if selected in nodes else None


def test_the_call_stack_of_a_program_with_one_thread_is_one_open_row_and_its_frames(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            assert _stack(window) == ["v MainThread", "    main  long.py:2", "    <module>  long.py:99"]
            assert _picked(window) == 1
    finally:
        window.close()


def test_the_stopped_thread_is_open_and_selected_and_the_other_is_collapsed(long_project, monkeypatch, log):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            assert _stack(window) == ["v MainThread", "    main  long.py:2", "    <module>  long.py:99", "> Worker"]
            assert _picked(window) == 1
            assert [r["arguments"]["threadId"] for r in log() if r["command"] == "stackTrace"] == [1]
    finally:
        window.close()


def test_picking_another_thread_reads_its_frames_and_selects_it(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            _pick(window, 3)

            app.wait_until(lambda: len(_stack(window)) == 6, 10)
            assert _stack(window)[3:] == ["v Worker", "    work  long.py:7", "    run  long.py:30"]
            app.wait_until(lambda: window.core.debugger.thread_id == 2, 5)
            app.wait_until(lambda: window._debug._shown_frame is not None and window._debug._shown_frame.id == 2000, 5)
            assert window._documents["long.py"].paused_line() == 6
    finally:
        window.close()


def test_picking_a_thread_opens_it_at_once_with_no_posted_call(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            worker = _flat(window)[3][0]
            posted_by_others = []
            window._post = lambda call: posted_by_others.append(call)  # other threads may post meanwhile

            window._debug._show_row(window.debug_stack_source.row(worker))

            assert window.debug_stack.is_expanded(worker)
    finally:
        window.close()


def test_picking_a_frame_of_another_thread_selects_that_thread_and_stepping_acts_on_it(
    long_project, monkeypatch, log
):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            _pick(window, 3)
            app.wait_until(lambda: len(_stack(window)) == 6, 10)
            _pick(window, 1)
            app.wait_until(lambda: window.core.debugger.thread_id == 1, 5)
            _pick(window, 5)
            app.wait_until(lambda: window.core.debugger.thread_id == 2, 5)

            window._debug.chosen("Step Over")

            app.wait_until(lambda: any(r["command"] == "next" for r in log()), 10)
            assert [r["arguments"] for r in log() if r["command"] == "next"] == [{"threadId": 2}]
    finally:
        window.close()


def test_a_thread_that_runs_on_is_not_read_when_picked(long_project, monkeypatch, log):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    monkeypatch.setenv("FAKE_DAP_ONE_STOPPED", "1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            assert _stack(window)[3] == "> Worker (running)"

            _pick(window, 3)

            _on_logic_thread(app, window, lambda: None)
            assert _stack(window)[3] == "> Worker (running)"
            assert [r["arguments"]["threadId"] for r in log() if r["command"] == "stackTrace"] == [1]
    finally:
        window.close()


def test_a_step_leaves_the_other_threads_collapsed_again(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            _pick(window, 3)
            app.wait_until(lambda: len(_stack(window)) == 6, 10)

            window._debug.chosen("Step Over")

            app.wait_until(lambda: window.core.debugger.state.stop == 2 and _stack(window)[-1:] == ["> Worker"], 10)
            assert _picked(window) == 1
    finally:
        window.close()


def test_a_dot_on_the_last_empty_line_of_a_file_is_not_moved_when_it_opens(project):
    core = open_workspace(project)
    core.breakpoints.toggle("a.py", 3)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=10) as app:
            window._open("a.py")

            app.wait_until(lambda: _mark_kinds(window) == [(3, "breakpoint")], 5)
            assert core.breakpoints.lines("a.py") == [3]
    finally:
        window.close()


def test_stepping_after_picking_a_thread_that_runs_acts_on_the_stopped_one(long_project, monkeypatch, log):
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    monkeypatch.setenv("FAKE_DAP_ONE_STOPPED", "1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            _pick(window, 3)
            _on_logic_thread(app, window, lambda: None)

            assert window.core.debugger.thread_id != 2
            window._debug.chosen("Step Over")

            app.wait_until(lambda: any(r["command"] == "next" for r in log()), 10)
            assert [r["arguments"] for r in log() if r["command"] == "next"] == [{"threadId": 1}]
    finally:
        window.close()


def _filters_of(window):
    source = window.debug_exceptions_source
    return [
        (source.label(row), source.checked(row))
        for section in (source.root_at(each) for each in range(source.root_count()))
        for row in (source.child_at(section, each) for each in range(source.child_count(section)))
    ]


def test_the_debug_panel_lists_the_adapters_exception_filters_and_ticking_one_sends_it(long_project, monkeypatch, log):
    monkeypatch.setenv("FAKE_DAP_FILTERS", "raised:Raised Exceptions:0,uncaught:Uncaught Exceptions:1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            assert _filters_of(window) == []

            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: _filters_of(window) == [("Raised Exceptions", False), ("Uncaught Exceptions", True)], 5)
            window.debug_exceptions_source.set_checked(window.debug_exceptions_source.child_at(0, 0), True)
            app.wait_until(
                lambda: [r["arguments"]["filters"] for r in log() if r["command"] == "setExceptionBreakpoints"][-1:]
                == [["raised", "uncaught"]],
                10,
            )
    finally:
        window.close()


def test_an_adapter_without_filters_leaves_the_section_out(long_project):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            assert window.debug_exceptions_source.root_count() == 0
            assert window.has_exception_filters.value is False
    finally:
        window.close()


def test_the_section_shows_while_the_adapter_offers_filters_and_goes_with_the_session(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_FILTERS", "raised:Raised Exceptions:0")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            app.wait_until(lambda: window.has_exception_filters.value, 5)

            window.core.commands.run("debug.stop")

            app.wait_until(lambda: not window.has_exception_filters.value, 5)
    finally:
        window.close()


def test_the_exception_note_is_not_put_on_a_line_of_another_file(long_project):
    from candide.core.debugger import DebugState, Frame

    window = _debugging(long_project)
    try:
        frame = Frame(1000, "main", "elsewhere.py", 3)
        window.core.debugger.state = DebugState("paused", "", (frame,), 1, exception="E: x")
        window._debug._shown_frame, window._debug._paused_path = frame, "long.py"

        assert window._debug._with_exception([]) == []

        window._debug._paused_path = "elsewhere.py"
        assert window._debug._with_exception([]) == [(3, "E: x", "error")]
    finally:
        window.close()


def test_a_failed_read_of_the_values_is_asked_again_at_the_next_state_of_the_same_stop(prog_project, monkeypatch):
    from concurrent.futures import Future

    window = _debugging_prog(prog_project)
    real, asked = debug_window.read_locals, []

    def flaky(debugger, frame_id):
        asked.append(frame_id)
        if len(asked) > 1:
            return real(debugger, frame_id)
        failed: Future = Future()
        failed.set_exception(RuntimeError("no"))
        return failed

    monkeypatch.setattr(debug_window, "read_locals", flaky)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: len(asked) == 1, 5)
            app.wait_until(lambda: window._debug._inline_frame is None, 5)

            window.core.debugger.publish(window.core.debugger.state)

            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)
    finally:
        window.close()


def test_an_exception_stop_shows_the_exception_in_the_status_and_on_the_paused_line_until_the_program_goes_on(
    long_project, monkeypatch
):
    monkeypatch.setenv("FAKE_DAP_EXCEPTION", "1")
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsExceptionInfoRequest")
    monkeypatch.setenv("FAKE_DAP_STAY", "1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: window._debug.inline_notes.get("long.py"), 10)
            assert window.status.value == "Paused at long.py:2 (exception): ValueError: boom"
            assert (1, "ValueError: boom", "error") in window._debug.inline_notes["long.py"]

            window._debug.chosen("Continue")

            app.wait_until(lambda: not window._debug.inline_notes.get("long.py"), 10)
    finally:
        window.close()


def test_the_debug_menu_offers_restart_and_run_to_cursor():
    texts = [item.text for item in menus.flat(menus.DEBUG_MENU)]

    assert {"Restart", "Run to Cursor"} <= set(texts)


def test_the_menu_runs_to_the_caret_line(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_RUN_TO_BREAKS", "1")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)
            window._documents["long.py"].set_caret(7, 0)
            app.wait_until(lambda: window._documents["long.py"].caret == (7, 0), 5)

            window._debug.chosen("Run to Cursor")

            app.wait_until(lambda: window.status.value.startswith("Paused at long.py:8"), 10)
    finally:
        window.close()


def test_the_menu_restarts_the_debugged_program(long_project, log):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            window._debug.chosen("Restart")

            app.wait_until(lambda: [r["command"] for r in log()].count("initialize") == 2, 10)
            app.wait_until(lambda: window.core.debugger.state.status == "paused", 10)
    finally:
        window.close()


def test_the_menu_steps_by_one_machine_instruction(long_project, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSteppingGranularity")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            window._debug.chosen("Step Over One Instruction")

            asked = lambda: [r["arguments"] for r in log() if r["command"] == "next"]
            app.wait_until(lambda: asked() == [{"threadId": 1, "granularity": "instruction"}], 10)
    finally:
        window.close()


def test_the_debug_menu_offers_the_by_instruction_group_only_for_a_debugger_that_shows_them(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsDisassembleRequest")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            assert window._menu_bar.needs()["instructions"] is False

            window._debug.debug_file()
            _paused(window, app)

            app.wait_until(lambda: window._menu_bar.needs()["instructions"] is True, 5)
            app.wait_until(lambda: "Show the Instructions Here" in [each["text"] for each in menu_items(window, "debug_menu")], 5)
    finally:
        window.close()


def test_the_instructions_are_a_tab_filled_again_at_the_next_stop(long_project, log, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsDisassembleRequest")
    monkeypatch.setenv("FAKE_DAP_POINTER", "0x401136")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug.debug_file()
            _paused(window, app)

            window.core.commands.run("window.show_instructions")

            app.wait_until(lambda: window.current_file.value == "instructions:", 5)
            page = window._file_pages._pages["instructions:"]
            app.wait_until(lambda: "\u2192 0x401136" in page.document.text, 20)
            assert window._tab_title("instructions:") == "Instructions"
            lines = page.document.text.splitlines()
            assert [line.startswith("\u2192") for line in lines].count(True) == 1
            assert lines[0].endswith("long.py:12") and not lines[1].endswith(":12")

            window._debug.chosen("Step Over")

            app.wait_until(lambda: page.document.text.splitlines()[0] != lines[0], 20)
            arrows = [line for line in page.document.text.splitlines() if line.startswith("\u2192")]
            assert arrows == ["\u2192 0x40113a  mov eax, 0x40113a    long.py:16"]
    finally:
        window.close()


def _scope_with_x(window, app):
    """The frame's own scope, open, its rows read."""
    source = window.debug_vars_source
    app.wait_until(lambda: source.root_count() == 1, 5)
    scope = source.root_at(0)
    source.child_count(scope)
    app.wait_until(lambda: source.child_count(scope) == 2, 5)
    return source, scope


def test_the_menu_changes_a_variable_but_not_a_scope(prog_project):
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            source, scope = _scope_with_x(window, app)
            x = source.child_at(scope, 0)
            menus = []
            window._post(lambda: menus.extend(window._debug._value_menu(source.expression(node), []) for node in (scope, x)))
            app.wait_until(lambda: menus, 5)

            assert menus == [["Show as Table", "-"], ["Show as Table", "Change Value\u2026", "-"]]

            window._debug.chosen("Continue")
            app.wait_until(lambda: window.core.debugger.state.status == "ended", 10)
            later = []
            window._post(lambda: later.append(window._debug._value_menu("x", [])))
            app.wait_until(lambda: later, 5)

            assert later == [["Show as Table", "-"]]  # there is nothing to change once it went on
    finally:
        window.close()


def done_with(result) -> concurrent.futures.Future:
    done: concurrent.futures.Future = concurrent.futures.Future()
    done.set_result(result)
    return done


def test_enter_changes_the_value_of_the_row_it_was_opened_on(prog_project, monkeypatch):
    window = _debugging_prog(prog_project)
    ran = []
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            source, scope = _scope_with_x(window, app)
            monkeypatch.setattr(window.core.debugger, "set_value", lambda *given: ran.append(given) or done_with("10"))

            window._post(lambda: setattr(window.debug_vars, "selected", source.child_at(scope, 0)))
            window._post(lambda: window._debug._variable_chosen("Change Value\u2026"))
            app.wait_until(lambda: window.value_popup.open, 5)
            assert window.value_title.value == "New value of x"
            assert window.value_text.value == "1"

            window._post(lambda: window._debug._value_submitted("10"))
            app.wait_until(lambda: ran, 5)

            assert ran == [("x", "10", 10, "x")]
            assert not window.value_popup.open
            app.wait_until(lambda: window.status.value == "x is now 10", 5)

            window._post(lambda: window._debug._variable_chosen("Change Value\u2026"))
            app.wait_until(lambda: window.value_popup.open, 5)
            state = window.core.debugger.state
            window._post(lambda: window.core.debugger.publish(dataclasses.replace(state, stop=state.stop + 1)))  # another stop, with other rows
            app.wait_until(lambda: window._debug._shown_stop == state.stop + 1, 5)
            window._post(lambda: window._debug._value_submitted("11"))
            app.wait_until(lambda: "was not changed" in window.status.value, 5)
            assert len(ran) == 1
    finally:
        window.close()


def test_a_value_left_as_it_was_asks_for_nothing(prog_project, monkeypatch):
    window = _debugging_prog(prog_project)
    ran = []
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            source, scope = _scope_with_x(window, app)
            monkeypatch.setattr(window.core.debugger, "set_value", lambda *given: ran.append(given))
            window._post(lambda: setattr(window.debug_vars, "selected", source.child_at(scope, 0)))

            for text in ("  ", "1"):  # empty, then the value it has already
                window._post(lambda: window._debug._variable_chosen("Change Value\u2026"))
                app.wait_until(lambda: window.value_popup.open, 5)
                window._post(lambda: window._debug._value_submitted(text))
                app.wait_until(lambda: not window.value_popup.open, 5)

            assert ran == []
    finally:
        window.close()


def test_a_watch_is_changed_by_its_expression(prog_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSetExpression")
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            window.core.commands.run("debug.add_watch", expression="x")
            app.wait_until(lambda: _watch_labels(window) == ["x = 1"], 10)
            window._post(lambda: setattr(window.debug_watches, "selected", window.debug_watches_source.root_at(0)))
            labels = []
            window._post(lambda: labels.extend(window._debug._value_menu(window._debug._chosen_watch(), ["Add watch"])))
            app.wait_until(lambda: labels, 5)

            assert labels == ["Show as Table", "Change Value\u2026", "-", "Add watch"]

            window._post(lambda: window._debug._watches_chosen("Change Value\u2026"))
            app.wait_until(lambda: window.value_popup.open, 5)
            assert window.value_title.value == "New value of x"
            window._post(lambda: window._debug._value_submitted("7"))

            app.wait_until(lambda: window.status.value == "x is now 7", 10)
            app.wait_until(lambda: _watch_labels(window) == ["x = 7"], 10)
    finally:
        window.close()


def test_a_changed_value_shows_at_once_beside_the_code_and_in_the_panel(prog_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_CAPS", "supportsSetVariable")
    window = _debugging_prog(prog_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _paused_prog(window, app)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py"), 10)
            source, scope = _scope_with_x(window, app)

            window._post(lambda: setattr(window.debug_vars, "selected", source.child_at(scope, 0)))
            window._post(lambda: window._debug._variable_chosen("Change Value\u2026"))
            app.wait_until(lambda: window.value_popup.open, 5)
            window._post(lambda: window._debug._value_submitted("10"))

            app.wait_until(lambda: window.status.value == "x is now 10", 10)
            app.wait_until(lambda: window._debug.inline_notes.get("prog.py", [])[-1:] == [(2, "point = Point, x = 10")], 10)
            source.child_count(scope)
            app.wait_until(lambda: source.child_count(scope) == 2, 10)
            assert [source.label(source.child_at(scope, index)) for index in range(2)] == ["x = 10", "point = Point"]
    finally:
        window.close()
