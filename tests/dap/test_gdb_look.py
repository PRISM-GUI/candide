"""With a real gdb: how values are said, and the expression that gives each."""

import pytest

from real_debuggers import stopped_in

_SOURCE = """
#include <map>
#include <memory>
#include <optional>
#include <string>
#include <vector>
struct Base { virtual ~Base() = default; int id = 1; };
struct Shape : Base { std::string name = "a"; std::vector<double> sides{1, 2, 4.5}; Shape* next = nullptr; };
unsigned char bytes[3] = {0, 9, 200};
struct { char text[8]; } named = {"ab"};
namespace Space { struct B { int x; }; }
int main() {
  Shape shape; Shape& alias = shape; Shape* there = &shape; Shape* none = nullptr;
  std::map<std::string, int> by_name{{"one", 1}, {"two words", 2}};
  std::vector<int> many(5000, 7), empty;
  std::optional<double> some = 2.5;
  int raw[3] = {1, 2, 3}; int (*block)[3] = &raw;
  struct { std::string said = "a [0] = {<X> = {...}, b"; } quoted; std::unique_ptr<int[]> owned(new int[2]{});
  std::map<int, std::vector<int>> lists{{4, {8, 9}}};
  struct { Space::B B; int C; } same{{5}, 6};
  return many.size() + raw[0] + (none == there) + alias.id;
}
"""


@pytest.fixture
def frame(tmp_path):
    with stopped_in(tmp_path, _SOURCE, 20) as (session, states):
        yield session, states[-1].frames[0].id


def _variables(session, frame):
    scope = next(each for each in session.scopes(frame).result(20) if each.name == "Locals")
    return {each.name: each for each in session.variables(scope.ref).result(20)}


def _inside(session, value):
    return {each.name: each for each in session.variables(value.ref).result(20)[:20]}


def test_what_holds_values_says_them(frame):
    held = _variables(*frame)

    assert held["shape"].value == '{<Base> = {id = 1}, name = "a", sides = std::vector of length 3, capacity 3 = {1, 2, 4.5}, next = 0x0}'
    assert held["by_name"].value == '{["one"] = 1, ["two words"] = 2}'
    assert held["many"].value == "5000 elements {7, 7, 7, 7, 7, 7...}"
    assert (held["empty"].value, held["some"].value, held["raw"].value) == ("{}", "std::optional = {2.5}", "{1, 2, 3}")
    assert held["quoted"].value == '{said = "a [0] = {<X> = {...}, b"}' and held["owned"].type == "std::unique_ptr<int []>"
    assert (held["by_name"].type, held["alias"].type, held["many"].type) == ("std::map<std::string, int>", "Shape &", "std::vector<int>")


def test_a_map_has_its_keys_and_a_reference_what_it_refers_to(frame):
    session, _frame = frame
    held = _variables(*frame)

    assert {name: each.value for name, each in _inside(session, held["by_name"]).items()} == {'["one"]': "1", '["two words"]': "2"}
    assert _inside(session, held["alias"])["name"].expression == "alias.name"
    assert held["none"].ref == 0  # nothing to open at the address 0


def test_each_value_says_the_expression_that_gives_it(frame):
    session, at = frame
    held = _variables(*frame)
    found = dict(held)
    for name in ("shape", "alias", "there", "by_name", "many", "some", "raw", "block", "lists", "same"):
        inside = _inside(session, held[name])
        found |= {f"{name} {inner}": each for inner, each in inside.items()}
        for inner, each in inside.items():
            if each.ref:
                found |= {f"{name} {inner} {last}": one for last, one in _inside(session, each).items()}

    expressions = {name: each.expression for name, each in found.items()}
    assert expressions["shape sides"] == "shape.sides" and expressions["shape sides [1]"] == "shape.sides[1]"
    assert expressions["there value name"] == "there->name" and expressions["raw 2"] == "raw[2]"
    for name, each in found.items():
        assert session.evaluate(each.expression, at, "watch").result(20).value == each.value, name


def test_the_lists_that_are_of_no_frame_open_too(frame):
    session, at = frame
    for scope in session.scopes(at).result(20):
        variables = session.variables(scope.ref).result(20)
        if scope.name == "Globals":
            assert {each.name: (each.value, each.expression) for each in variables}["bytes"] == ("{0, 9, 200}", "bytes")
            assert {each.name: each.value for each in variables}["named"] == '{text = "ab"}'


@pytest.mark.parametrize(
    "asked, inside, expression", [("alias", "name", "alias.name"), ("raw + 0", "value", "*(raw + 0)"), ("*there", "name", "there->name")]
)
def test_what_is_in_a_watch_is_named_after_it(frame, asked, inside, expression):
    session, at = frame
    found = _inside(session, session.evaluate(asked, at, "watch").result(20))[inside]

    assert found.expression == expression
    assert session.evaluate(expression, at, "watch").result(20).value == found.value


def test_fortran_has_its_own_way_to_name_a_part(tmp_path):
    source = """program a
  type :: point
    real(8) :: x
  end type
  type(point) :: many(3)
  integer :: grid(2,3), low(-1:2)
  grid = reshape([1, 2, 3, 4, 5, 6], [2, 3]); low = [9, 8, 7, 6]; many%x = [1, 2, 3]
  print *, grid, low, many%x
end program
"""
    with stopped_in(tmp_path, source, 7, name="a.f90") as (session, states):
        frame = states[-1].frames[0].id
        held = _variables(session, frame)
        column = _inside(session, held["grid"])["2"]
        found = [
            column,
            _inside(session, column)["1"],
            _inside(session, held["low"])["-1"],
            _inside(session, _inside(session, held["many"])["3"])["x"],
        ]
        again = [session.evaluate(each.expression, frame, "watch").result(20).value for each in found]

    assert [each.expression for each in found] == ["grid(:,2)", "grid(1,2)", "low(-1)", "many(3)%x"]
    assert again == [each.value for each in found] == ["(3, 4)", "3", "9", "3"]


def test_what_the_compiler_kept_no_trace_of_does_not_hide_the_rest(tmp_path):
    source = """
#include <cstdio>
struct Pair { int a; int b; };
__attribute__((noinline)) int use(int argc) {
  int* gone = new int[argc]; int& lost = *new int(argc); int kept = argc + 1;
  std::printf("%d %d %d\\n", kept, gone[0], lost);
  std::puts("b");
  std::puts("c");
  return kept;
}
int main(int argc, char**) { return use(argc); }
"""
    with stopped_in(tmp_path, source, 7, optimized="-O2") as (session, states):
        frame = states[-1].frames[0].id
        found = {}
        for scope in session.scopes(frame).result(20):
            if scope.name in ("Locals", "Arguments"):
                found |= {each.name: each for each in session.variables(scope.ref).result(20)}
        for each in found.values():
            if each.ref:
                session.variables(each.ref).result(20)

    assert found["kept"].value == "2"
    assert {found[name].value for name in ("gone", "lost")} == {"<optimized out>"}
