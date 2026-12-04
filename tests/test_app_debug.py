import pytest

prism = pytest.importorskip("prism")

from candide.app import build_window
from candide.core.core import open_workspace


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
