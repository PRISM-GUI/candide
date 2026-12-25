import pathlib

import pytest

from candide.core.location import Position
from candide.plugins.compiler_column import column_said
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


# What GCC 16 (cells, a tab going to the next multiple of 8) and clang 22 (bytes) print for `nope`.
_TABBED = '\tauto s = "é漢😀"; int z = nope;'
_CARET = ('    2 |         auto s = "é漢😀"; int z = nope;', "      |                                   ^~~~")


def _column_of(tmp_path, source, *lines):
    (tmp_path / "a.cpp").write_text(f"int main() {{\n{source}\n}}\n", encoding="utf-8")
    (fact,) = diagnostics(lines, tmp_path, tmp_path)
    return fact.location.range.start.character, fact.data["column"]


def test_the_column_is_the_editors_with_tabs_and_wide_letters(tmp_path):
    at = _TABBED.index("nope") + 1  # the emoji is two UTF-16 units
    assert _column_of(tmp_path, _TABBED, "a.cpp:2:35: error: gcc", *_CARET) == (at, 34)
    assert _column_of(tmp_path, _TABBED, "a.cpp:2:32: error: clang", *_CARET) == (at, 31)


def test_without_a_caret_the_column_counts_bytes(tmp_path):
    assert _column_of(tmp_path, _TABBED, "a.cpp:2:32: error: clang")[0] == _TABBED.index("nope") + 1


def test_a_column_past_the_line_is_its_end_and_msvcs_is_kept(tmp_path):
    assert _column_of(tmp_path, "é;", "a.cpp:2:99: error: x")[0] == 2
    assert _column_of(tmp_path, _TABBED, "a.cpp(2,30): error C2065: x")[0] == 29


def _on_a_terminal(width, *lines):
    """The rows of a terminal that wide, which leaves out the blanks at the end of each."""
    return "\n".join(line[at : at + width].rstrip() for line in lines for at in range(0, len(line), width))


@pytest.mark.parametrize("width", [28, 30, 40, 44, 60, 200])
def test_a_message_cut_in_rows_by_a_terminal(width):
    code = "\tint é = 1; int a_long_name = 2; int z = nope;"
    column = code.expandtabs(8).index("nope")
    source = f"   12 | {code.expandtabs(8)}"
    caret = f"      | {' ' * column}^~~~"
    said = _on_a_terminal(width, "$ make", f"a.cpp:12:{column + 1}: error: 'nope' was not declared in this scope", source, caret, "$ ")
    assert column_said(said, "src/a.cpp", 11, column, code) == code.index("nope")


def test_clangs_bytes_in_a_message_cut_in_rows():
    code = "\tint é = 1; int a_long_name = 2; int z = nope;"
    column = len(code[: code.index("nope")].encode())
    shown = code.expandtabs(8)
    said = _on_a_terminal(40, f"a.cpp:12:{column + 1}: error: no 'nope'", f"   12 | {shown}", f"      | {' ' * shown.index('nope')}^~~~")
    assert column_said(said, "src/a.cpp", 11, column, code) == code.index("nope")
    assert column_said(f"a.cpp:12:{column + 1}: error: no", "src/a.cpp", 11, column, code) == code.index("nope")


def test_gfortran_says_the_place_first_and_the_message_below(tmp_path):
    lines = """../src/a.f90:4:12-20:

    4 |   total = nothing(3)
      |            1
Error: Function 'nothing' at (1) has no IMPLICIT type
../src/a.f90:7:4:

    7 |   x = 1
      |    1
......
../src/a.f90:9:4:

    9 |   y = 1
      |    2
Warning: One at (1) and another at (2) [-Wall]
../src/a.f90:2:7:

    2 |   use gone
      |       1
Fatal Error: Cannot open module file 'gone.mod'
compilation terminated.""".splitlines()
    found = diagnostics(lines, tmp_path / "build", tmp_path)
    assert [(fact.location.path, fact.location.range.start.line, fact.location.range.start.character, fact.data["severity"]) for fact in found] == [
        ("src/a.f90", 3, 11, "error"), ("src/a.f90", 6, 3, "warning"), ("src/a.f90", 1, 6, "error")]
    assert found[0].message == "Function 'nothing' at (1) has no IMPLICIT type"
