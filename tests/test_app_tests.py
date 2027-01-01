"""The Tests panel in the window, on real pytest runs."""

import shutil
import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.meson import meson_program
from candide.ui.tests_panel import NO_TESTS

SUITE = "from helper import check\n\n\ndef test_good():\n    pass\n\n\ndef test_bad():\n    check()\n"
HELPER = "def check():\n    x = 1\n    assert x == 2\n"


@pytest.fixture
def window(tmp_path):
    (tmp_path / "test_a.py").write_text(SUITE, encoding="utf-8")
    (tmp_path / "helper.py").write_text(HELPER, encoding="utf-8")
    opened = build_window(open_workspace(tmp_path))
    yield opened
    opened.close()


def _done(window):
    return window.tests_idle.value and not window.tests_summary.value.startswith("Running")


def _row(window, label):
    source = window.tests_source
    file = source.root_at(0)
    rows = [source.child_at(file, index) for index in range(source.child_count(file))]
    return next(row for row in rows if source.label(row) == label)


def test_run_all_then_a_double_click_goes_to_the_failing_line(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        assert window.tests_summary.value.startswith("Find")
        window._post(window._tests.run)
        app.wait_until(lambda: window.tests_busy.value, 10)
        app.wait_until(lambda: _done(window), 30)
        assert window.tests_summary.value == "1 failed, 1 passed"
        assert window.status.value.startswith("1 failed, 1 passed (in ")
        assert "helper.py:3" in window.run_lines.text and "error" in window.problem_count.value

        window._post(lambda: window.tests_source.activate(_row(window, "test_bad")))
        app.wait_until(lambda: window.current_path == "helper.py", 10)
        assert window._current_line() == ("helper.py", 2)

        (tmp_path / "helper.py").write_text("def check():\n    pass\n", encoding="utf-8")
        window._post(lambda: window._run_chosen("Run Failed Tests"))
        app.wait_until(lambda: window.tests_summary.value == "2 passed" and _done(window), 30)
        assert window.status.value.startswith("1 passed")


def test_what_ran_last_runs_again_when_a_file_is_saved(window, tmp_path):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._go_to_line("helper.py", 0))
        app.wait_until(lambda: window.current_path == "helper.py", 10)
        window._post(lambda: window._tests.run(["test_a.py::test_bad"]))
        app.wait_until(lambda: window.tests_summary.value == "1 failed" and _done(window), 30)

        window._post(lambda: (window._documents["helper.py"].replace((2, 11), (2, 17), "1 == x == 1"), window.save_current()))  # longer: of the same length, in the same second, Python runs what it compiled before
        app.wait_until(lambda: not window._modified, 10)
        assert _done(window) and window.tests_summary.value == "1 failed"  # the box is not ticked

        window.tests_on_save.value = True
        window._post(window.save_current)
        app.wait_until(lambda: window.tests_summary.value == "1 passed" and _done(window), 30)  # that test alone


def test_a_save_while_tests_run_runs_them_once_more_after(window, monkeypatch):
    tests, ran = window._tests, []
    with prism.headless(window, timeout=30) as app:
        window._post(lambda: window._tests._start("tests.find"))
        app.wait_until(lambda: tests._known() and _done(window), 20)
        monkeypatch.setattr(tests, "run", lambda ids=None: ran.append(ids))
        window.tests_on_save.value = True

        def save_while_running():
            monkeypatch.setattr(tests, "_running", 1)
            tests.saved(["helper.py"]), tests.saved(["test_a.py"]), tests.saved(["README.md"])
            assert ran == []
            monkeypatch.setattr(tests, "_running", 0)
            tests._show_running(), tests._show_running()

        window._post(save_while_running)
        app.wait_until(lambda: ran, 10)
        window._post(lambda: tests.saved(["README.md"]))
        window._post(lambda: ran.append("end"))
        app.wait_until(lambda: "end" in ran, 10)
        assert ran == [None, "end"]


def test_the_test_at_the_caret_runs_alone(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._go_to_line("test_a.py", 4))
        app.wait_until(lambda: window.current_path == "test_a.py", 10)
        window._post(lambda: window._run_chosen("Run Test at Cursor"))
        app.wait_until(lambda: window.tests_summary.value == "1 passed" and _done(window), 30)  # nobody asked for the tests yet
        printed = window.run_lines.text
        window._post(lambda: window._tests._start("tests.find"))
        app.wait_until(lambda: window.tests_summary.value == "1 passed, 1 not run" and _done(window), 30)
        assert window.run_lines.text == printed  # the names go in no console
        window._post(lambda: window._run_chosen("Run Test at Cursor"))
        app.wait_until(lambda: window.tests_summary.value == "1 passed, 1 not run" and _done(window), 30)
        assert window._editor_menu_items()[:2] == ["Run Test at Cursor", "Debug Test at Cursor"]
        window._post(lambda: window._go_to_line("test_a.py", 1))
        app.wait_until(lambda: window._current_line() == ("test_a.py", 1), 10)
        assert "Run Test at Cursor" not in window._editor_menu_items()


def test_run_all_tests_runs_pytest_and_the_filter_shows_failures(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._run_chosen("Run All Tests"))
        app.wait_until(lambda: window.tests_summary.value == "1 failed, 1 passed", 30)
        window.tests_failed_only.value = True
        app.wait_until(lambda: window.tests_source.child_count(window.tests_source.root_at(0)) == 1, 5)
        window.tests_rows.selected = _row(window, "test_bad")
        window._post(lambda: window._tests._chosen("Open"))
        app.wait_until(lambda: window.current_path == "test_a.py", 5)
        assert window._current_line() == ("test_a.py", 7)


def test_without_a_test_file_there_is_no_panel(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    window = build_window(open_workspace(tmp_path))
    try:
        assert "tests" not in {name for name, *_ in window.core.panels.entries()}
        window._run_chosen("Run All Tests")
        assert window.status.value == NO_TESTS
    finally:
        window.close()


def test_coverage_colours_the_line_numbers_until_a_line_is_edited(window):
    pytest.importorskip("pytest_cov")
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._go_to_line("helper.py", 0))
        app.wait_until(lambda: window.current_path == "helper.py", 10)
        window.tests_coverage.value = True
        app.wait_until(lambda: window.tests_coverage.value, 5)
        window._post(window._tests.run)
        document = window._documents["helper.py"]
        app.wait_until(lambda: document.line_coverage == [(0, True), (1, True), (2, True)], 30)
        app.wait_until(lambda: window.tree_source.note(window.tree_source.id_of("helper.py")) == "100 %", 10)
        window._post(lambda: document.set_text("def check():\n    x = 2\n    assert x == 2\n"))
        app.wait_until(lambda: len(document.line_coverage) < 3, 10)


MESON = """project('demo')
test('good', find_program('true'))
test('bad', find_program('false'), suite: 'unit')
"""


@pytest.fixture
def meson_window(tmp_path):
    """A Meson project with a pytest file too, and a build folder."""
    if shutil.which("meson") is None or shutil.which("ninja") is None or shutil.which("false") is None:
        pytest.skip("needs meson, ninja, true and false")
    (tmp_path / "meson.build").write_text(MESON, encoding="utf-8")
    (tmp_path / "test_a.py").write_text(SUITE, encoding="utf-8")
    done = subprocess.run([*meson_program(), "setup", "builddir"], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    opened = build_window(open_workspace(tmp_path))
    yield opened
    opened.close()


def test_tests_that_the_build_leaves_out_are_brought_in_with_a_click(tmp_path):
    if shutil.which("meson") is None or shutil.which("ninja") is None or shutil.which("true") is None:
        pytest.skip("needs meson, ninja and true")
    (tmp_path / "meson.build").write_text("project('demo')\nif get_option('with_tests')\n  test('mine', find_program('true'))\nendif\n", encoding="utf-8")
    (tmp_path / "meson_options.txt").write_text("option('with_tests', type: 'boolean', value: false)\n", encoding="utf-8")
    subprocess.run([*meson_program(), "setup", "builddir"], cwd=tmp_path, check=True, capture_output=True)
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            app.wait_until(lambda: window.core.workspace.active_build is not None and window._tests._model is not None, 10)
            assert not window.of_there.value
            window._post(lambda: window._run_chosen("Run All Tests"))
            app.wait_until(lambda: window.of_text.value == "The project's own tests are not in this build: its option with_tests is off.", 30)
            window.of_yes.value += 1
            app.wait_until(lambda: window.tests_summary.value == "1 passed" and not window.of_there.value, 30)
    finally:
        window.close()


def test_in_a_meson_project_the_panel_lists_and_runs_mesons_tests_not_pytest(meson_window):
    window = meson_window
    source = window.tests_source
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window.tests_summary.value == "2 not run", 10)
        assert [source.label(source.root_at(index)) for index in range(source.root_count())] == ["unit", "good"]
        assert not window.tests_by_pytest.value and not window.tests_counted.value  # a build option says it there
        window.layout.auto_open = "tests"
        window._post(lambda: window._run_chosen("Run All Tests"))
        app.wait_until(lambda: window.tests_summary.value == "1 failed, 1 passed" and _done(window), 30)
        assert window.layout.auto_open == "tests"  # the Build panel does not fold it away
        assert " test -C " in window.build_lines.text and "pytest" not in window.run_lines.text
        window._post(lambda: window._run_chosen("Run Failed Tests"))
        app.wait_until(lambda: window.build_lines.text.splitlines()[0].endswith(" bad") and _done(window), 30)
        assert window.tests_summary.value == "1 failed, 1 passed"
        asked = []
        window._failures.ask_about = lambda *told: asked.append(told)
        window._post(lambda: window._tests._ask_about(window._tests._known()["bad"]))
        app.wait_until(lambda: asked, 5)
        assert asked[0][:2] == ("bad", "meson test -C builddir bad")
        started, bad = [], window.tests_source._id("bad")
        window._watched_runs.has_valgrind = lambda: True
        window._watched_runs.check_test = lambda name: started.append(name)
        window._post(lambda: setattr(window.tests_rows, "selected", bad))
        app.wait_until(lambda: window._tests._menu()[:5] == ["Run", "Run Until It Fails", "Debug", "Profile", "Find Memory Errors"], 5)
        window._debug.start = lambda _language, command, args: started.append((command, args))
        window._profile._run = lambda command, **args: started.append((command, args))
        for label in ("Debug", "Profile", "Find Memory Errors"):
            window._post(lambda label=label: window._tests._chosen(label))
        app.wait_until(lambda: started == [("debug.build_test", {"name": "bad"}), ("run.profile_build_test", {"name": "bad"}), "bad"], 5)


def test_a_failed_build_test_that_says_its_line_opens_there(meson_window, tmp_path):
    window = meson_window
    (tmp_path / "t.cpp").write_text("\n" * 9, encoding="utf-8")
    script = tmp_path / "said.sh"
    script.write_text("#!/bin/sh\necho '../t.cpp:7: ERROR: CHECK( 1 == 2 ) is NOT correct!'\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    with (tmp_path / "meson.build").open("a", encoding="utf-8") as file:
        file.write("test('said', find_program('./said.sh'))\n")
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window.tests_summary.value == "2 not run", 10)
        window._post(lambda: window._run_chosen("Run All Tests"))
        app.wait_until(lambda: window.tests_summary.value == "2 failed, 1 passed" and _done(window), 30)
        window._post(lambda: window._tests._open(window._tests._known()["said"]))
        app.wait_until(lambda: "t.cpp" in window._documents and window._documents["t.cpp"].caret[0] == 6, 10)


def test_a_meson_project_whose_build_declares_no_test_uses_pytest(meson_window, tmp_path):
    window = meson_window
    with prism.headless(window, timeout=60) as app:
        (tmp_path / "builddir" / "meson-info" / "intro-tests.json").write_text("[]", encoding="utf-8")
        window._post(window._meson.refresh)
        app.wait_until(lambda: window.tests_by_pytest.value, 10)
        assert window.tests_summary.value.startswith("Find")


def test_the_first_look_at_the_panel_finds_the_tests_of_a_trusted_folder(tmp_path):
    (tmp_path / "test_a.py").write_text(SUITE, encoding="utf-8")
    (tmp_path / "helper.py").write_text(HELPER, encoding="utf-8")
    for trusted in (False, True):
        if trusted:
            Trust().trust(tmp_path)
        window = build_window(open_workspace(tmp_path))
        try:
            with prism.headless(window, timeout=60) as app:
                assert not window.core.tests.known()
                window._post(lambda: window._reveal_panel("tests"))
                app.wait_until(lambda: "tests" in window.layout.shown, 10)
                if trusted:
                    app.wait_until(lambda: window.tests_summary.value == "2 not run" and _done(window), 30)
                else:
                    app.wait_until(lambda: window._tests._looked, 10)
                    assert not window.tests_busy.value
        finally:
            window.close()


def test_a_suite_runs_whole_and_a_test_until_it_fails(meson_window):
    window, ran = meson_window, []
    with prism.headless(window, timeout=60) as app:
        app.wait_until(lambda: window.tests_summary.value == "2 not run", 10)
        window._tests._start = lambda command, **arguments: ran.append((command, arguments))
        unit = window.tests_source.root_at(0)
        window._post(lambda: setattr(window.tests_rows, "selected", unit))
        app.wait_until(lambda: window._tests._menu()[:3] == ["Run", "Run Until It Fails", "-"], 5)
        for label in ("Run", "Run Until It Fails"):
            window._post(lambda label=label: window._tests._chosen(label))
        app.wait_until(lambda: len(ran) == 2, 5)
        assert ran == [("meson.test", {"names": ["bad"]}), ("meson.test", {"names": ["bad"], "repeat": 100})]


EXTENSION = """project('demo', 'c')
python = import('python').find_installation('python3', required: false)
if not python.found() or not python.dependency(required: false).found()
  error('no Python to build for')
endif
subdir('demo')
test('good', find_program('true'))
"""
CORE = """#include <Python.h>
static PyObject *value(PyObject *self, PyObject *args) { return PyLong_FromLong(VALUE); }
static PyMethodDef methods[] = {{"value", value, METH_NOARGS, ""}, {0}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_core", 0, -1, methods};
PyMODINIT_FUNC PyInit__core(void) { return PyModule_Create(&module); }
"""


def test_the_pytest_tests_of_a_package_that_meson_builds_show_beside_mesons_and_import_what_is_built(tmp_path):
    files = {
        "meson.build": EXTENSION,
        "demo/meson.build": "python.extension_module('_core', '../core.c')\nconfigure_file(input: '__init__.py', output: '__init__.py', copy: true)\n",
        "demo/__init__.py": "from ._core import value\n",
        "core.c": CORE.replace("VALUE", "3"),
        "pytest.ini": "[pytest]\n",
        "tests/test_a.py": "import demo\n\n\ndef test_value():\n    assert demo.value() == 3\n",
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    if subprocess.run([*meson_program(), "setup", "builddir"], cwd=tmp_path, capture_output=True).returncode != 0:
        pytest.skip("needs meson, ninja, a C compiler and Python's headers")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=90) as app:
            window._post(lambda: window._reveal_panel("tests"))
            app.wait_until(lambda: window.tests_summary.value == "1 not run", 20)  # pytest's are not looked for before the module is there
            assert not window._tests._looked
            window._post(lambda: window._run_chosen("Run All Tests"))
            app.wait_until(lambda: window.tests_summary.value == "2 passed" and _done(window), 60)
            assert set(window._tests._known()) == {"good", "tests/test_a.py::test_value"}
            (tmp_path / "core.c").write_text(CORE.replace("VALUE", "4"), encoding="utf-8")
            window._post(lambda: window._tests.run(["tests/test_a.py::test_value"]))  # built again first
            app.wait_until(lambda: window.tests_summary.value == "1 failed, 1 passed" and _done(window), 60)
    finally:
        window.close()


def test_the_cocotb_test_at_the_caret_runs_with_all_its_cases(tmp_path, monkeypatch):
    (tmp_path / "counter.sv").write_text("module counter (input logic clk);\nendmodule\n")
    test = "@cocotb.test()\nasync def test_it(dut):\n    ...\n"
    (tmp_path / "test_counter.py").write_text(f"import cocotb\n{test}@cocotb.parametrize(a=[1, 2])\n{test.replace('test_it', 'table')}")
    (tmp_path / "test_tool.py").write_text("def test_a():\n    pass\n")  # pytest's, which has nothing to say of the others
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    ran = []
    monkeypatch.setattr(window._tests, "run", lambda ids=None, **_how: ran.append(ids))
    try:
        with prism.headless(window, timeout=30) as app:
            for line, name in ((2, "test_it"), (6, "table")):
                window._post(lambda line=line: window._go_to_line("test_counter.py", line))
                app.wait_until(lambda line=line: window._current_line() == ("test_counter.py", line), 10)
                window._post(window._tests.run_at_caret)
                app.wait_until(lambda name=name: ran[-1:] == [[f"test_counter::{name}"]], 10)
    finally:
        window.close()
