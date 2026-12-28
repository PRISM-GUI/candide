import pathlib

import pytest

from candide.core.location import Position
from candide.plugins.compiler_column import column_said
from candide.plugins import compiler_output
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


def test_what_gcc_cannot_do_is_an_error():
    """As for a chip without a floating point unit, with a GCC made for one that has it."""
    said, crashed = _facts("../a.c:41:9: sorry, unimplemented: Thumb-1 'hard-float' VFP ABI", "../a.c:5:1: internal compiler error: Segmentation fault")
    assert (said.data["severity"], said.message) == ("error", "Thumb-1 'hard-float' VFP ABI")
    assert (crashed.data["severity"], crashed.message) == ("error", "Segmentation fault")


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
    assert warning.data["severity"] == "warning" and warning.data["notes"] == ["src/a.h:2:3: see declaration of 'y'"]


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


STL = "/usr/include/c++/16/bits/stl_algo.h"


def _said(fact):
    return fact.location.path, fact.location.range.start.line + 1, fact.message, fact.data["notes"]


def test_a_librarys_template_that_fails_is_an_error_where_the_project_uses_it():
    assert [_said(fact) for fact in _facts(
        "In file included from /usr/include/c++/16/algorithm:63,",
        "                 from ../src/a.h:3:",
        f"{STL}: In instantiation of \u2018constexpr void std::__insertion_sort(_Iterator, _Iterator) [with _Iterator = P*]\u2019:",
        f"{STL}:1916:31:   required from \u2018constexpr void std::__sort(_Iterator, _Iterator)\u2019",
        " 1916 |           std::__final_insertion_sort(__first, __last, __comp);",
        "../src/a.cpp:5:30:   required from here",
        "    5 |   std::vector<P> v; std::sort(v.begin(), v.end());",
        f"{STL}:1781:21: error: no match for call to \u2018(std::less<void>) (P&, P&)\u2019",
        "../src/a.cpp:9:3: error: \u2018x\u2019 was not declared in this scope",
    )] == [
        ("src/a.cpp", 5, "no match for call to \u2018(std::less<void>) (P&, P&)\u2019", [
            f"{STL}:1781:21: here", f"{STL}:1916:31: required from \u2018constexpr void std::__sort(_Iterator, _Iterator)\u2019", "src/a.cpp:5:30: required from here",
        ]),
        ("src/a.cpp", 9, "\u2018x\u2019 was not declared in this scope", []),
    ]


def test_the_errors_that_follow_in_the_same_template_come_from_the_same_line():
    used = ["In file included from a.cpp:1:", f"{STL}: In instantiation of \u2018void f() [with _Iterator = P*]\u2019:", "../src/a.cpp:5:30:   required from here"]
    facts = _facts(
        *used, f"{STL}:91:17: error: one", "In file included from /usr/include/c++/16/algorithm:62:", "  \u2022 there are 2 candidates",
        f"{STL}:93:21: error: two", "../src/a.cpp:9:3: error: three", f"{STL}:95:1: error: four",
        *used, f"{STL}:97:1: error: five", "[2/3] Compiling C++ object b.o", f"{STL}:99:1: error: six",
    )
    assert [_said(fact)[:3] for fact in facts] == [
        ("src/a.cpp", 5, "one"), ("src/a.cpp", 5, "two"), ("src/a.cpp", 9, "three"), (STL, 95, "four"), ("src/a.cpp", 5, "five"), (STL, 99, "six"),
    ]


def test_clang_says_where_it_comes_from_after_the_error():
    assert [_said(fact) for fact in _facts(
        "In file included from ../src/a.cpp:1:",
        f"{STL}:237:8: error: no matching function for call to object of type 'std::less<void>'",
        f"{STL}:4817:12: note: in instantiation of function template specialization 'std::__sort<P *>' requested here",
        "../src/a.cpp:5:26: note: in instantiation of function template specialization 'std::sort<P *>' requested here",
        "/usr/include/c++/16/bits/stl_function.h:598:2: note: candidate template ignored: could not match '_Tp *' against 'P'",
    )] == [("src/a.cpp", 5, "no matching function for call to object of type 'std::less<void>'", [
        f"{STL}:237:8: here",
        f"{STL}:4817:12: in instantiation of function template specialization 'std::__sort<P *>' requested here",
        "src/a.cpp:5:26: in instantiation of function template specialization 'std::sort<P *>' requested here",
        "/usr/include/c++/16/bits/stl_function.h:598:2: candidate template ignored: could not match '_Tp *' against 'P'",
    ])]


def test_an_error_in_the_projects_own_template_stays_there():
    assert [_said(fact) for fact in _facts(
        "../src/a.h: In instantiation of \u2018T twice(T) [with T = P]\u2019:",
        "../src/a.cpp:4:7:   required from here",
        "../src/a.h:5:44: error: no match for \u2018operator*\u2019 (operand types are \u2018P\u2019 and \u2018int\u2019)",
    )] == [("src/a.h", 5, "no match for \u2018operator*\u2019 (operand types are \u2018P\u2019 and \u2018int\u2019)", ["src/a.cpp:4:7: required from here"])]


def test_a_librarys_error_relocated_to_a_line_with_a_tab_is_at_the_editors_column(tmp_path):
    code = "\tstd::sort(v.begin(), v.end());"
    shown = code.expandtabs(8)
    column = shown.index("v.begin")
    (tmp_path / "a.cpp").write_text(f"int main() {{\n{code}\n}}\n", encoding="utf-8")
    (fact,) = diagnostics(
        [
            f"{STL}: In instantiation of 'void f()':",
            f"a.cpp:2:{column + 1}:   required from here",
            f"    2 | {shown}",
            f"      | {' ' * column}^~~~~",
            f"{STL}:91:17: error: no match for 'call'",
        ],
        tmp_path,
        tmp_path,
    )
    assert (fact.location.path, fact.location.range.start) == ("a.cpp", Position(1, code.index("v.begin")))
    assert fact.data["column"] == column


def test_the_notes_of_recent_gcc_are_a_list():
    assert [_said(fact) for fact in _facts(
        "../src/a.cpp:6:7: error: no matching function for call to \u2018take(double)\u2019",
        "    6 |   take(3.0);",
        "  \u2022 there are 2 candidates",
        "In file included from ../src/a.cpp:1:",
        "    \u2022 candidate 1: \u2018void take(int*)\u2019",
        "      ../src/a.h:7:6:",
        "          7 | void take(int*); void take(char*, int);",
        "    * candidate 2: \u2018void take(char*, int)\u2019",
        "      ../src/a.h:7:23:",
        "      \u2022 candidate expects 2 arguments, 1 provided",
        "          \u2022 /usr/include/c++/16/concepts: In substitution of \u2018template<class T> void whole(T)\u2019:",
    )] == [("src/a.cpp", 6, "no matching function for call to \u2018take(double)\u2019", [
        "src/a.h:7:6: candidate 1: \u2018void take(int*)\u2019", "src/a.h:7:23: candidate 2: \u2018void take(char*, int)\u2019", "candidate expects 2 arguments, 1 provided",
    ])]


def test_why_a_template_cannot_be_used_is_its_first_note():
    [fact] = _facts(
        "../src/a.cpp:5:30: error: no match for call", "  \u2022 candidate 1: \u2018less\u2019", "      \u2022 required from here", "        ../src/a.cpp:5:30:",
        "      \u2022 error: no match for \u2018operator<\u2019", "        /usr/f.h:600:44:", "      \u2022 required from here", "        ../src/a.cpp:5:30:",
    )
    assert fact.data["notes"] == ["/usr/f.h:600:44: error: no match for \u2018operator<\u2019", "candidate 1: \u2018less\u2019", "src/a.cpp:5:30: required from here"]


def test_a_warning_in_an_inlined_function_of_a_library_is_where_it_is_called():
    assert [_said(fact)[:2] for fact in _facts(
        "In function \u2018void* memcpy(void*, const void*, size_t)\u2019,",
        "    inlined from \u2018int main()\u2019 at ../src/a.cpp:7:20:",
        "/usr/include/bits/string_fortified.h:29:33: warning: \u2018__builtin_memcpy\u2019 writing 8 bytes into a region of size 4 [-Wstringop-overflow=]",
        "/usr/include/a.h:1:1: warning: alone",
    )] == [("src/a.cpp", 7), ("/usr/include/a.h", 1)]


def test_a_flood_of_warnings_does_not_hide_the_error_after_it():
    flood = [f"/w/a.c:{line}:1: warning: unused" for line in range(1, compiler_output.MOST_OF_A_KIND + 500)]
    found = _facts(*flood, "/w/a.c:9:1: note: declared here", "/w/b.c:3:1: error: no", "/w/b.c:4:1: note: here")
    assert [bool(fact.data["notes"]) for fact in found[-2:]] == [False, True]
    assert len(found) == compiler_output.MOST_OF_A_KIND + 1 and found[-1].message == "no"


def test_what_the_compiler_says_of_its_command_is_told_once(tmp_path):
    def failed(name: str) -> list[str]:
        command = f"arm-none-eabi-g++ -I../src -pthread -MQ {name}.o -o {name}.o -c ../src/{name}"
        return [f"FAILED: [code=1] {name}.o ", command, "arm-none-eabi-g++: error: unrecognized command-line option '-pthread'"]

    lines = [*failed("a.cpp"), *failed("b.cpp"), "g++ -o prog a.o", "g++: error: a.o: No such file or directory", "clang: error: linker command failed with exit code 1"]
    facts = diagnostics(lines, tmp_path / "build", tmp_path)
    assert [(fact.location.path, fact.location.range.start.line, fact.message) for fact in facts] == [
        ("src/a.cpp", 0, "unrecognized command-line option '-pthread' (the compiler, of the command for this file and 1 other)")
    ]
    (tmp_path / "cross.ini").write_text("[binaries]\nc = 'x'\n# '-pthread'\nc_args = ['-pthreads', '-pthread']\n")
    (fact,) = diagnostics(lines, tmp_path / "build", tmp_path)
    assert (fact.location.path, fact.location.range.start.line, fact.message.partition(" (")[2]) == ("cross.ini", 3, "the compiler, of the command for a.cpp and 1 other)")
    clang = ["clang -MQ a.o -o a.o -c ../src/a.c", "clang: error: unknown argument: '-pthread'"]
    assert diagnostics(clang, tmp_path / "build", tmp_path)[0].location.path == "cross.ini"


def test_another_program_that_fails_is_no_compiler(tmp_path):
    lines = ["cc -o a.o -c ../a.c", "tar: error: no such file", "make: error: x"]
    assert diagnostics(lines, tmp_path / "build", tmp_path) == []


def test_a_file_that_several_programs_compile_says_each_thing_once():
    warning = ["../src/a.c:3:5: warning: unused variable 'x' [-Wunused-variable]", "../src/a.c:3:9: note: here"]
    found = diagnostics([*warning, "../src/a.c:4:5: warning: unused variable 'x' [-Wunused-variable]", *warning], pathlib.Path("/p/b"), pathlib.Path("/p"))
    assert [(fact.location.range.start.line, len(fact.data["notes"])) for fact in found] == [(2, 1), (3, 0)]
