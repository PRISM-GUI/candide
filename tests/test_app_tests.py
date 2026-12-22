"""The Tests panel in the window, on real pytest runs."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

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


def test_the_test_at_the_caret_runs_alone(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._go_to_line("test_a.py", 4))
        app.wait_until(lambda: window.current_path == "test_a.py", 10)
        window._post(lambda: window._run_chosen("Run Test at Cursor"))
        app.wait_until(lambda: "No known test" in window.status.value, 10)
        window._post(lambda: window._tests._start("tests.find"))
        app.wait_until(lambda: window.tests_summary.value == "2 not run" and _done(window), 30)
        assert "test_good" not in window.run_lines.text  # the names go in no console
        window._post(lambda: window._run_chosen("Run Test at Cursor"))
        app.wait_until(lambda: window.tests_summary.value == "1 passed, 1 not run" and _done(window), 30)


def test_the_build_menus_test_runs_pytest_without_meson_and_the_filter_shows_failures(window):
    with prism.headless(window, timeout=60) as app:
        window._post(lambda: window._build_chosen("Test"))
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
        assert window.status.value == "This project has no pytest test file"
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
