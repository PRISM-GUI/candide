"""The window on a Rust project: the Build menu, the Cargo panel, the Tests panel and the debugger, with the real cargo."""

import prism
import pytest
from conftest import menu_items

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from tests_helpers_cargo import LIB, gdb_works, make_project, needs_cargo

UNIT = "src/lib.rs::tests::"
EXAMPLE = "src/lib.rs::doc::add (line 3)"


@pytest.fixture
def opened(tmp_path):
    windows = []

    def open_it(**how):
        windows.append(build_window(open_workspace(make_project(tmp_path, **how))))
        return windows[-1]

    yield open_it
    for window in windows:
        window.close()


def _items(window, menu):
    return [item["text"] for item in menu_items(window, menu)]


def _panel_items(window, label):
    source = window.tests_source
    window.tests_rows.selected = next(node for node in map(source._id, source._under) if source.key_of(node) == label)
    return window._tests._menu()


@needs_cargo
def test_a_rust_project_builds_runs_and_tests_from_the_window(opened):
    window = opened()
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: window.meson_targets_source.root_count() == 3, 30)
        source = window.meson_targets_source
        assert [(source.label(row), source.note(row)) for row in range(3)] == [("demo (library)", ""), ("demo", "executable"), ("hello (example)", "executable")]
        assert window.meson_folder.value == "Builds the debug profile" and window.meson_untrusted.value is False
        assert _items(window, "build_menu") == ["Build", "Build Target\u2026", "Run Test\u2026", "Check the Code", "Wipe and Rebuild", "Cancel", "Build Profile\u2026"]
        assert "Cargo" in _items(window, "view_menu") and "Debug Target\u2026" in _items(window, "debug_menu")
        assert {"Run Target\u2026", "Run Options\u2026", "Run All Tests"} <= set(_items(window, "run_menu"))
        app.press_keys(["Ctrl+B"])
        app.wait_until(lambda: window.status.value.startswith("Build: "), 60)
        assert "1 warning" in window.status.value
        window._post(lambda: window._go_to_line("src/main.rs", 0))
        app.wait_until(lambda: window.current_path == "src/main.rs", 10)
        window._post(window._runs.file)
        app.wait_until(lambda: "3 = 3, slow: false" in window.run_lines.text, 30)

        window._post(window._tests.run)
        app.wait_until(lambda: UNIT + "fails" in window._tests._known() and window._tests._known()[UNIT + "fails"].bad, 60)
        failed = window._tests._known()[UNIT + "fails"]
        assert failed.message.startswith("assertion `left == right` failed") and failed.failed_at == ("src/lib.rs", 21)
        assert window.tests_summary.value == "1 failed, 4 passed, 1 skipped"
        window._post(lambda: window._tests._open(failed))
        app.wait_until(lambda: window._current_line() == ("src/lib.rs", 21), 10)
        assert window._tests._command_of(failed.id) == "cargo test -- --exact tests::fails"

        (window.core.workspace.root / "src/lib.rs").write_text(LIB.replace("4);", "3);"))
        window._post(lambda: window._run_chosen("Run Failed Tests"))
        app.wait_until(lambda: window._tests._known()[UNIT + "fails"].result == "OK", 60)
        assert [result.name for result in window.core.commands.run("cargo.model").results] == [UNIT + "fails"]


@needs_cargo
def test_the_rows_of_the_tests_panel(opened):
    window = opened()
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: UNIT + "adds" in window.tests_source._under, 30)
        assert _panel_items(window, UNIT + "adds") == ["Run", "Debug", "Profile", "Open", "-", "Copy name", "Copy error"]
        assert _panel_items(window, "src/lib.rs::tests") == ["Run", "-", "Copy name", "Copy error"]
        assert window.tests_by_pytest.value is False
        window._post(lambda: window._go_to_line("tests/whole.rs", 2))
        app.wait_until(lambda: window.current_path == "tests/whole.rs", 10)
        window._post(lambda: window._run_chosen("Run Test at Cursor"))
        app.wait_until(lambda: window._tests._known()["tests/whole.rs::adds"].result == "OK", 60)
        assert window.tests_summary.value == "1 passed, 4 not run"
        window._post(lambda: window._tests.run([EXAMPLE]))
        app.wait_until(lambda: EXAMPLE in window.tests_source._under, 60)
        assert _panel_items(window, EXAMPLE) == ["Run", "Open", "-", "Copy name", "Copy error"]


@needs_cargo
def test_a_python_package_written_in_rust_shows_the_tests_of_both(opened):
    window = opened(**{
        "pyproject.toml": '[project]\nname = "demo"\nversion = "1"\n[build-system]\nrequires = ["maturin"]\nbuild-backend = "maturin"\n',
        "tests/test_demo.py": "def test_good():\n    pass\n\n\ndef test_bad():\n    assert 1 == 2\n",
    })
    bad = {UNIT + "fails", "tests/test_demo.py::test_bad"}
    with prism.headless(window, timeout=120) as app:
        app.wait_until(lambda: UNIT + "adds" in window._tests._known(), 30)
        window._post(window._tests.run)
        app.wait_until(lambda: {test.id for test in window._tests._known().values() if test.bad} == bad, 90)
        app.wait_until(lambda: window.tests_idle.value, 30)
        assert window.tests_by_pytest.value and window._tests._known()["tests/whole.rs::adds"].result == "OK"
        assert "Debug" in _panel_items(window, "tests/test_demo.py") and "Debug" not in _panel_items(window, "tests/whole.rs")
        began = []
        window._tests._start = lambda command, **arguments: began.append((command, arguments))
        window._tests.run_failed()
        assert began == [("cargo.test", {"names": [UNIT + "fails"], "coverage": False}), ("tests.run", {"ids": ["tests/test_demo.py::test_bad"], "coverage": False})]


@needs_cargo
@pytest.mark.skipif(not gdb_works(), reason="needs a gdb that may stop programs")
def test_a_program_and_a_test_are_debugged(opened):
    window = opened()
    debugger = window.core.debugger
    stopped = lambda path, line: debugger.state.status == "paused" and (debugger.state.frames[0].path, debugger.state.frames[0].line) == (path, line)
    with prism.headless(window, timeout=180) as app:
        app.wait_until(lambda: UNIT + "adds" in window._tests._known(), 30)
        window.core.commands.run("debug.toggle_breakpoint", path="src/main.rs", line=2)
        window._post(lambda: window._go_to_line("src/main.rs", 0))
        app.wait_until(lambda: window.current_path == "src/main.rs", 10)
        window._post(window._debug.debug_file)
        app.wait_until(lambda: stopped("src/main.rs", 2), 60)
        assert "1" in str(window.core.commands.run("debug.evaluate", expression="unused"))
        window.core.commands.run("debug.stop")
        app.wait_until(lambda: debugger.state.status in ("idle", "ended"), 20)
        window.core.commands.run("debug.toggle_breakpoint", path="src/lib.rs", line=15)
        window._post(lambda: window._tests._debug(UNIT + "adds"))
        app.wait_until(lambda: stopped("src/lib.rs", 15), 60)
        window.core.commands.run("debug.stop")


def test_a_folder_that_is_not_trusted_says_what_is_off(opened, tmp_path):
    window = opened(trusted=False)
    with prism.headless(window, timeout=60) as app:
        assert window.meson_untrusted.value and window.meson_folder.value == "Cargo runs programs that the project brings."
        assert "Cargo runs programs" in window.trust_text.value
        assert ("Cargo", "trust this folder to build it") in [(row[0], row[1]) for row in window._start.project._shown]
        app.press_keys(["Ctrl+B"])
        app.wait_until(lambda: window.trust_popup.open, 10)
        window._post(window._git._trusted)
        app.wait_until(lambda: Trust().trusts(tmp_path), 10)
