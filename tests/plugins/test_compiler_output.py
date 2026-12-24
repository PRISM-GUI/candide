import pathlib

from candide.core.location import Position
from candide.plugins.compiler_output import diagnostics, location_of

ROOT = pathlib.Path("/w")
BUILD = ROOT / "builddir"


def _facts(*lines):
    return diagnostics(lines, BUILD, ROOT)


def test_an_error_becomes_a_fact_at_its_place():
    (fact,) = _facts("../src/a.cpp:12:5: error: 'x' was not declared in this scope")
    assert fact.kind == "diagnostic"
    assert fact.source == "meson.build"
    assert fact.location.path == "src/a.cpp"
    assert fact.location.range.start == Position(11, 4)
    assert fact.message == "'x' was not declared in this scope"
    assert fact.data["severity"] == "error"


def test_warnings_count_and_a_fatal_error_is_an_error():
    warning, fatal = _facts(
        "../a.c:1:1: warning: unused variable 'y' [-Wunused-variable]",
        "../b.c:2:10: fatal error: nope.h: No such file or directory",
    )
    assert warning.data["severity"] == "warning"
    assert fatal.data["severity"] == "error"
    assert fatal.location.path == "b.c"


def test_a_note_belongs_to_the_diagnostic_above_it():
    (fact,) = _facts(
        "../a.c:3:5: error: conflicting types for 'f'",
        "/usr/include/v.h:3:1: note: previous declaration of 'f' was here",
    )
    assert fact.data["notes"] == ["/usr/include/v.h:3:1: previous declaration of 'f' was here"]


def test_a_place_outside_the_workspace_stays_absolute():
    (fact,) = _facts("/usr/include/v.h:3:1: error: broken header")
    assert fact.location.path == "/usr/include/v.h"


def test_progress_lines_are_not_facts_and_a_missing_column_is_zero():
    facts = _facts(
        "[3/14] Compiling C++ object tests/test_dock.p/test_dock.cpp.o",
        "FAILED: tests/test_dock.p/test_dock.cpp.o",
        "ninja: build stopped: subcommand failed.",
        "../a.c:3: error: x",
    )
    assert len(facts) == 1
    assert facts[0].location.range.start == Position(2, 0)


def test_a_note_with_nothing_above_is_dropped():
    assert _facts("../a.c:1:1: note: in expansion of macro") == []


def test_location_of_a_line():
    assert location_of("../hello.c:3:5: error: x", BUILD, ROOT) == ("hello.c", 2, 4)
    assert location_of("ninja: no work to do.", BUILD, ROOT) is None


def test_msvc_errors_are_read_with_their_code():
    error, fatal, warning = _facts(
        "../src/a.cpp(12,5): error C2065: 'x': undeclared identifier",
        "../src/b.cpp(3): fatal error C1083: Cannot open include file: 'nope.h'",
        "../src/a.cpp(7,1): warning C4100: 'y': unreferenced parameter",
        "../src/a.h(2,3): note: see declaration of 'y'",
    )
    assert (error.location.path, error.location.range.start) == ("src/a.cpp", Position(11, 4))
    assert error.message == "'x': undeclared identifier [C2065]"
    assert fatal.data["severity"] == "error" and fatal.location.range.start == Position(2, 0)
    assert warning.data["severity"] == "warning" and warning.data["notes"] == ["../src/a.h:2:3: see declaration of 'y'"]


def test_a_drive_is_part_of_the_files_name():
    from candide.plugins.compiler_output import COMPILER_LINE, MSVC_LINE

    assert MSVC_LINE.match(r"C:\w\a.cpp(12): error C2065: no")["file"] == r"C:\w\a.cpp"
    assert COMPILER_LINE.match("C:/w/a.cpp:3:4: error: no")["file"] == "C:/w/a.cpp"
    assert MSVC_LINE.match("ninja: build stopped (1): error") is None
