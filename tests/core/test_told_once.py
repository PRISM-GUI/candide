from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.told_once import times, told_once


def problem(message, line=3, notes=(), source="meson.build", severity="error"):
    at = Position(line, 4)
    return Fact("diagnostic", Location("a.hpp", Range(at, at)), source, None, message, data={"severity": severity, "notes": list(notes)})


def test_a_mistake_in_a_template_is_one_problem_whatever_the_types():
    first = problem("no matching function for call to 'mask<reg_t<long, 1>, 3, 5>()'", notes=["main.cpp:8:1: required from here"])
    others = [problem(f"no matching function for call to 'mask<reg_t<long, {n}>, 3, 5>()'", notes=[f"main.cpp:{n}:1: required from here"]) for n in (9, 10)]
    (said,) = told_once([first, *others])
    assert said.message == first.message and times(said) == 3
    assert said.data["notes"] == ["main.cpp:8:1: required from here", "main.cpp:9:1: required from here", "main.cpp:10:1: required from here"]
    assert "times" not in first.data  # the fact itself does not change


def test_two_names_a_warning_and_another_line_stay_apart():
    apart = [problem("'a' was not declared"), problem("'b' was not declared"), problem("'f<int>' is bad"), problem("'f<int>' is bad", severity="warning", line=4), problem("'f<char>' is bad", line=5)]
    assert told_once(apart) == apart


def test_a_warning_does_not_hide_an_error_said_of_the_same_place():
    both = [problem("'f<int>' is bad", severity="warning"), problem("'f<int>' is bad")]
    assert told_once(both) == both


def test_what_a_compiler_and_its_server_say_of_a_warning_line_is_one():
    said = told_once([problem('#warning "no FPU" [-Wcpp]', severity="warning"), problem('"no FPU"', source="lsp:cpp", severity="warning")])
    assert len(said) == 1


def test_the_shapes_of_the_quotes_do_not_make_two_of_one_mistake():
    """GCC gives a name the quotes of a book; clangd, those of a terminal."""
    compiler = problem("\u2018count\u2019 was not declared in this scope [-Werror]", source="meson.build")
    server = problem("'count' was not declared in this scope", source="lsp:cpp")
    (said,) = told_once([compiler, server])
    assert said.message == compiler.message and times(said) == 1  # the same mistake, not two alike


def test_a_long_line_of_quotes_is_read_at_once():
    assert len(told_once([problem("'a<" * 50_000)])) == 1
