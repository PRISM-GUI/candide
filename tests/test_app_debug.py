import concurrent.futures
import dataclasses
import json
import pathlib
import sys
import threading
import types

import pytest

prism = pytest.importorskip("prism")

from candide import app as app_module
from candide.app import build_window
from candide.core import debug_adapters
from candide.core.core import open_workspace
from candide.core.languages import Debugger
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
        with prism.headless(window, timeout=10) as app:
            window._offer_install(core.languages.get("cpp"), lambda: None)
            app.wait_until(lambda: window._choices is not None, 5)
            assert [label for label, _action in window._choices] == [
                "lldb-dap (not installed)",
                "gdb (not installed)",
            ]

            window._choices[0][1]()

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

            window._post(lambda: window._offer_install(core.languages.get("cpp"), lambda: None))
            app.wait_until(lambda: window._choices is not None, 5)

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
            window._debug_file()

            app.wait_until(lambda: window.quick_open.open, 10)
            assert [label for label, _action in window._choices] == ["debugpy (not installed: install)"]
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


def test_a_frame_without_a_source_shows_in_the_stack_and_opens_nothing(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_SOURCE", "none")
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


@pytest.fixture
def library(long_project, tmp_path_factory, monkeypatch):
    path = tmp_path_factory.mktemp("library") / "lib.py"
    path.write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    path.chmod(0o444)
    monkeypatch.setenv("FAKE_DAP_SOURCE", str(path))
    return path


def _in_library(window, app, library):
    window._debug_file()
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
            window._debug_file()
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

            window._run_file()
            assert window.status.value == "lib.py is a library file: it is not run"
            window._debug_file()
            assert window.status.value == "lib.py is a library file: it is not debugged"
            assert window.core.debugger.state is stop
    finally:
        window.close()


def test_a_refused_step_keeps_the_frame_the_user_chose(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "next")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)
            window.debug_frames.selected = 1
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
            shown = []
            original = window._show_frame
            window._show_frame = lambda frame: (shown.append(frame.id), original(frame))[1]

            window.core.commands.run("debug.step_over")

            app.wait_until(lambda: window.status.value == "Step over failed: refused", 10)
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)
            assert window.debug_frames.selected == 1
            assert 1000 not in shown
    finally:
        window.close()


def test_a_message_while_paused_does_not_open_the_frame_again(long_project, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "setBreakpoints")
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            window._debug_file()
            _paused(window, app)
            shown = []
            original = window._show_frame
            window._show_frame = lambda frame: (shown.append(frame.id), original(frame))[1]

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
            window._offer_install(core.languages.get("cpp"), lambda: None)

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
            assert project_view.editors == [{}]
    finally:
        window.close()


def test_a_breakpoint_set_in_a_library_file_is_sent_and_shown(long_project, library, log):
    window = _debugging(long_project)
    try:
        with prism.headless(window, timeout=20) as app:
            _in_library(window, app, library)
            document = window._documents[str(library)]

            window.core.breakpoints.toggle(str(library), 2)

            app.wait_until(lambda: document.gutter_marks() == [(2, "breakpoint")], 5)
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
            window._debug_file()
            _paused(window, app)
            window.debug_frames.selected = 1
            app.wait_until(lambda: window._documents["long.py"].paused_line() == 98, 5)

            window.core.breakpoints.toggle("long.py", 5)

            app.wait_until(lambda: window.status.value.startswith("Breakpoints of long.py refused"), 5)
            assert window.debug_frames.selected == 1
            assert window._documents["long.py"].paused_line() == 98
    finally:
        window.close()
