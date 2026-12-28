"""The Time tab: how long a program takes, beside a time measured before."""

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.timing_tab import TIMING_KEY, WHOLE

APP = """\
import pathlib, time
time.sleep(float(pathlib.Path("wait").read_text()))
print("BenchmarkSum-8 \\t 1000\\t 250 ns/op")
"""


@pytest.fixture
def window(tmp_path):
    (tmp_path / "app.py").write_text(APP)
    (tmp_path / "wait").write_text("0.3")  # seen on a loaded machine too
    (tmp_path / "notes.md").write_text("# Notes\n")
    Trust().trust(tmp_path)
    window = build_window(open_workspace(tmp_path))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def _see(window, path):
    window._post(lambda: window._open(path))
    window.app.wait_until(lambda: window.current_path == path, 20)


def _rows(window):
    source = window.ti_rows_source
    return [[source.cell_text(row, col) for col in range(source.column_count())] for row in range(source.row_count())]


def test_a_program_is_timed_and_compared_with_the_time_before(window):
    _see(window, "app.py")
    window._post(lambda: window._run_chosen("Time It\u2026"))
    window.app.wait_until(lambda: window.current_file.value == TIMING_KEY and window.ti_there.value, 40)
    whole, sums = _rows(window)
    assert whole[0] == WHOLE and whole[1].endswith("ms") and whole[3:] == ["", ""]
    assert sums == ["BenchmarkSum", "250 ns", "0 s", "", ""]
    assert "app.py takes" in window.status.value and "runs" in window.ti_title.value

    (window.core.workspace.root / "wait").write_text("0.0")
    window._post(window._timing._time)
    window.app.wait_until(lambda: len(window._timing._measures) == 2, 40)
    whole, sums = _rows(window)
    assert whole[4].endswith("faster") and whole[3].endswith("ms") and sums[4] == "about the same"
    assert "faster" in window.status.value and len(window.ti_before.options) == 1


def test_a_program_chosen_during_a_run_is_timed_after_it(window):
    (window.core.workspace.root / "other.py").write_text("import time\ntime.sleep(0.01)\n")
    _see(window, "app.py")
    window._post(lambda: window._timing.time("app.py"))
    window._post(lambda: window._timing.time("other.py"))
    window.app.wait_until(lambda: bool(window._timing._measures) and window._timing._measures[0].program == "other.py", 60)
    assert window.ti_title.value.startswith("other.py, ")


def test_what_goes_wrong_is_said_and_a_page_is_no_program(window):
    (window.core.workspace.root / "wait").write_text("no number")
    _see(window, "app.py")
    window._post(lambda: window._run_chosen("Time It\u2026"))
    window.app.wait_until(lambda: window.ti_has_said.value, 40)
    assert "code 1" in window.ti_said.value and "ValueError" in window.ti_said.value and not window.ti_there.value
    assert window.ti_title.value == window.status.value == "app.py: not timed"

    window._post(lambda: window.open_files.erase(window.open_files.to_list().index(TIMING_KEY)))
    _see(window, "notes.md")
    window._post(lambda: window._run_chosen("Time It\u2026"))
    window.app.wait_until(lambda: window.status.value == "Open the file to time first", 10)
    assert TIMING_KEY not in window.open_files.to_list()
