import pathlib

from candide.core.output import OutputEvent
from candide.plugins.meson_jobs import RunResult
from candide.ui.build_log import MAX_LINES, BuildLog

ROOT = pathlib.Path("/w")


def _run(log, *lines, title="meson compile", summary="done in 1.0 s", tone="muted"):
    log.apply(OutputEvent(1, "start", title=title))
    log.apply(OutputEvent(1, "lines", lines=lines))
    log.apply(OutputEvent(1, "finish", summary=summary, tone=tone))


def test_a_run_shows_its_title_lines_and_summary():
    log = BuildLog()
    _run(log, "a", "b", summary="failed in 2.1 s")
    assert log.lines == ["$ meson compile", "a", "b", "failed in 2.1 s"]


def test_the_rows_tone_candides_own_lines_and_take_the_ends_tone():
    log = BuildLog()
    _run(log, "out", summary="exited with code 3", tone="error")
    assert log.rows == [
        ("$ meson compile", "muted"),
        ("out", "normal"),
        ("exited with code 3", "error"),
    ]


def test_a_clear_then_new_lines_carry_their_own_tones():
    log = BuildLog()
    _run(log, "old", tone="error")
    log.rows = []
    log.apply(OutputEvent(2, "lines", lines=("new",)))
    assert log.rows == [("new", "normal")]
    assert log.lines == ["new"]


def test_a_new_run_clears_the_last_one():
    log = BuildLog()
    _run(log, "old")
    _run(log, "new", title="meson test")
    assert log.lines == ["$ meson test", "new", "done in 1.0 s"]


def test_an_error_line_is_a_jump_target():
    log = BuildLog()
    _run(log, "[1/2] Compiling C object hello.p/hello.c.o", "../hello.c:3:5: error: x")
    assert log.target(2, ROOT / "builddir", ROOT) == ("hello.c", 2, 4)
    assert log.target(1, ROOT / "builddir", ROOT) is None
    assert log.target(99, ROOT / "builddir", ROOT) is None


def test_only_the_last_lines_are_kept():
    log = BuildLog()
    _run(log, *[f"line {i}" for i in range(MAX_LINES + 10)])
    assert len(log.lines) == MAX_LINES
    assert log.lines[-1] == "done in 1.0 s"


def test_a_result_reads_as_one_line():
    assert str(RunResult("meson compile -C b", 1, False, 2.04, errors=1, warnings=2)) == (
        "failed: 1 error, 2 warnings (2.0 s)"
    )
    assert str(RunResult("meson test -C b", 1, False, 1.0, failed_tests=("a", "b"))) == (
        "failed: tests a, b (1.0 s)"
    )
    assert str(RunResult("x", 0, False, 0.5)) == "done (0.5 s)"
    assert str(RunResult("x", -1, True, 3.0)) == "cancelled"
    assert str(RunResult("", -1, False, 0.0)) == "no build folder"
