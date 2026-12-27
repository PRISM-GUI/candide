import pytest

from candide.dap import looks


def test_gdb_loads_what_says_values_but_not_on_a_board():
    told = looks.command(["gdb", "--quiet"], "gdb", reads_only=False)
    assert told[:2] == ["gdb", "--quiet"] and any(each.endswith("gdb_look.py") for each in told)
    assert not any(each.endswith("gdb_look.py") for each in looks.command(["gdb"], "gdb", reads_only=True))
    assert looks.command(["lldb-dap"], "lldb", reads_only=False) == ["lldb-dap"]


def test_lldb_is_told_with_the_program():
    given = looks.arguments({"program": "a", "initCommands": ["first"]}, "lldb", reads_only=False)
    first, load = given["initCommands"]
    assert (given["program"], given["enableAutoVariableSummaries"], first) == ("a", True, "first")
    assert load.startswith('command script import "') and load.endswith('lldb_look.py"')
    assert looks.arguments({"program": "a"}, "gdb", reads_only=False) == {"program": "a"}


@pytest.mark.parametrize("said", ["(*( (const double *)0x6902020))", "words._M_h._M_before_begin._M_nxt->[0]", "m.__tree_.x", "*(there)", "0"])
def test_what_lldb_says_that_is_no_expression_is_left_out(said):
    assert looks.path(said, "lldb") == ""
    assert looks.path(said, "gdb") == said


def test_the_other_expressions_of_lldb_stay():
    for said in ("shape.name", "shape.next->name", "raw[2]", "grid[1][0]"):
        assert looks.path(said, "lldb") == said


def test_lldb_is_asked_for_no_cast_to_a_const_type():
    assert looks.asked("*(const double *)p + (std::vector<int> const &)v", "lldb") == "*(double *)p + (std::vector<int> &)v"
    assert looks.asked('f("(const x)")', "lldb") == 'f("(const x)")'
    assert looks.asked("f('(', (const int *)p)", "lldb") == "f('(', (const int *)p)"
    assert looks.asked("*(const double *)p", "gdb") == "*(const double *)p"
    assert looks.asked("const_cast<const A*>(a)", "lldb") == "const_cast<const A*>(a)"


def test_a_text_is_named_as_people_write_it():
    assert looks.kind("std::map<std::basic_string<char>, int>") == "std::map<std::string, int>"
    assert looks.kind("std::basic_string_view<char>") == "std::string_view"
