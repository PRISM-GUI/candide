"""Assembly read as functions, from what GCC, clang and clang for a Mac wrote of one file (fixtures/assembly_*.s)."""

import pathlib
import posixpath

import pytest

from candide.core import assembly
from candide.core.assembly import (
    Listing, differences, holding, lines_around, listing, mangled, moved, parse, readable, starting_in, undecorated,
)

FIXTURES = pathlib.Path(__file__).parent.parent / "fixtures"
FILE = "/tmp/asmtry/src/shapes.cpp"
SUM, PICK = "_ZN6shapes3sumEii", "_Z4picki"


def _as_written(path):
    """The compiler's text names files as Linux does."""
    return posixpath.normpath(path.replace("\\", "/"))


def _read(name):
    return parse((FIXTURES / f"assembly_{name}.s").read_text(), "/tmp/asmtry/src/build", _as_written)


def _one(functions, name):
    return next(one for one in functions if one.name.lstrip("_") == name.lstrip("_"))


@pytest.mark.parametrize("compiler", ["gcc", "clang", "mac"])
def test_the_functions_and_the_lines_their_instructions_come_from(compiler):
    functions = _read(compiler)
    assert {one.name.lstrip("_") for one in functions} == {
        name.lstrip("_") for name in (SUM, PICK, "_Z7biggestIiET_S0_S0_", "_Z7biggestIlET_S0_S0_")
    }
    total = _one(functions, SUM)
    assert total.start[0] == FILE and total.start[1] in (8, 10)
    assert {row.place[1] for row in total.rows if row.place} <= set(range(4, 14))
    assert not any(row.text.startswith((".", "#", ";")) for row in total.rows if not row.is_label)
    assert {10, 11} <= {row.place[1] for row in total.rows if row.place}


@pytest.mark.parametrize("compiler", ["gcc", "clang", "mac"])
def test_only_the_labels_jumped_to_are_left(compiler):
    functions = _read(compiler)
    for one in functions:
        said = " ".join(row.text for row in one.rows if not row.is_label)
        assert all(row.text in said or row.text in one.tables for row in one.rows if row.is_label)
    assert any(row.is_label for row in _one(functions, SUM).rows)


def test_the_places_a_switch_jumps_to_are_kept_and_its_table_is_not():
    rows = _one(_read("gcc"), PICK).rows
    labels = [row.text for row in rows if row.is_label]
    assert {".L11", ".L13", ".L15", ".L16", ".L17"} <= set(labels) and ".L12" not in labels


def test_an_instruction_may_come_from_another_file():
    text = 'f:\n\t.file 1 "a.cpp"\n\t.file 2 "/usr/include" "b\\303\\251.h"\n\t.loc 1 3 1\n\tpush\t%rbp\n\t.loc 2 9 1\n\tnop\n\t.loc 1 0 1\n\tret\n'
    (one,) = parse(text, "/p", _as_written)
    assert [row.place for row in one.rows] == [("/p/a.cpp", 3), ("/usr/include/b\u00e9.h", 9), None]


def test_data_and_what_is_said_of_the_code_are_no_function():
    text = 'counter:\n\t.long 5\nf:\n1:\tlock; incl (%rdi)\n\tjne 1b\n.Lnone:\n\tret\n\t.section .debug_info\n.Linfo:\n\t.long .Lnone\n'
    (one,) = parse(text, "/p", _as_written)
    assert (one.name, [row.text for row in one.rows]) == ("f", ["1", "lock; incl (%rdi)", "jne 1b", "ret"])


def test_which_functions_the_lines_are_of():
    functions = _read("gcc")
    assert [one.name for one in starting_in(functions, FILE, 8, 13)] == [SUM]
    assert len(starting_in(functions, FILE, 16, 19)) == 2  # a template, for each type it was made for
    assert starting_in(functions, FILE, 3, 5) == [] and starting_in(functions, "/other.cpp", 1, 99) == []
    assert [one.name for one in holding(functions, FILE, 26, 26)] == [PICK]


def test_without_a_language_server_the_assembly_tells_where_a_function_is():
    functions = _read("gcc")
    assert lines_around(functions, FILE, 11) == (8, 13)
    assert lines_around(functions, FILE, 25)[0] == 23
    assert lines_around(functions, FILE, 99) is None
    assert lines_around(_read("mac"), FILE, 8) == (8, 12)  # clang gives its first line no instruction


def test_a_listing_has_readable_names_and_a_place_for_each_line():
    functions = _read("gcc")
    names = {SUM: "shapes::sum(int, int)", PICK: "pick(int)"}
    assert set(names) <= set(mangled(functions))
    assert readable("call\t_ZN6shapes3sumEii@PLT", names) == "call\tshapes::sum(int, int)@PLT"
    shown = listing([_one(functions, SUM), _one(functions, PICK)], names, 1000)
    lines = shown.text.split("\n")
    assert lines[0] == "shapes::sum(int, int):" and shown.places[0] == (FILE, 8)
    assert len(lines) == len(shown.places) and "pick(int):" in lines and ".L3:" in lines
    assert "    testl   %esi, %esi" in lines and lines.index("    testl   %esi, %esi") in shown.rows_of((FILE, 10))
    assert shown.instructions == sum(line.startswith("    ") for line in lines) and shown.left_out == 0
    cut = listing(functions, names, 5)
    assert len(cut.places) == 5 and cut.left_out > 0 and listing([], {}, 5) == Listing()


def test_what_differs_between_two_results():
    one = Listing("f():\n.L3:\n    movl    $1, %eax\n    jne     .L3\n    ret")
    other = Listing("f():\n.L7:\n    movl    $2, %eax\n    jne     .L7\n    nop\n    ret")
    assert differences(one, other) == ([(2, 1, "modified")], [(2, 1, "modified"), (4, 1, "added")])
    assert differences(one, one) == ([], [])


@pytest.mark.parametrize("after, lines", [
    ("a\nb\nc\nd\ne\nf", (2, 3)),  # below
    ("x\na\nb\nc\nd\ne", (3, 4)),  # above
    ("a\nb\nx\nc\nd\ne", (2, 4)),  # within
    ("a\nbb\nc\nd\ne", (2, 3)),
    ("a\nx\nb\nc\nd\ne", (3, 4)),  # just above
    ("a\nd\ne", (2, 2)),  # taken away
])
def test_the_lines_asked_for_follow_the_edits(after, lines):
    assert moved((2, 3), "a\nb\nc\nd\ne", after) == lines


@pytest.mark.parametrize("mach_o", [False, True])
def test_of_a_file_full_of_functions_only_those_of_the_source_are_read(monkeypatch, mach_o):
    monkeypatch.setattr(assembly, "_WORTH_CUTTING", 2)
    one = '{0}:\n{1}\t.loc 2 3 1\n\tret\n\t.cfi_endproc\n'
    head = "\t.build_version macos, 14, 0\n" if mach_o else '\t.file "a.cpp"\n'
    text = head + one.format("f1", '\t.file 2 "/usr/x.h"\n') + one.format("f2", '\t.file 1 "src/a.cpp"\n\t.loc 1 7 2\n\tnop\n') + "\t.section .rodata\n.LJTI0_0:\n\t.long .LBB0\n" + one.format("f3", "") + one.format("f4", "")
    found = assembly.parse(assembly.about(text, "a.cpp"), "/p", _as_written)
    assert [one.name for one in found] == ["f2", "f3"]  # the one after it may begin with its table
    assert [row.place for row in found[0].rows] == [("/p/src/a.cpp", 7), ("/usr/x.h", 3)] and ".LBB0" in found[0].tables
    assert assembly.about(text, "other.cpp") == text


def test_the_names_of_visual_c_are_made_readable():
    text = '"?half@@YAMM@Z":\n\tcallq\t"?half@?$B@N@a@@QEAANAEBNPEAH@Z"\n\tretq\n'
    functions = parse(text, "/tmp")
    assert mangled(functions) == ["?half@?$B@N@a@@QEAANAEBNPEAH@Z", "?half@@YAMM@Z"]
    names = undecorated("?half@?$B@N@a@@QEAANAEBNPEAH@Z\na::B<double>::half(double const &, int *)\n\n?bad\n\n?half@@YAMM@Z\nhalf(float)\n\n")
    assert listing(functions, names, 10).text.splitlines()[:2] == ["half(float):", "    callq   a::B<double>::half(double const &, int *)"]
