"""With a real lldb: how values are said, and which exception is thrown."""

import pytest

from candide.ui.debug_panel import part_of
from real_debuggers import LIBCXX, stopped_in
from test_dap_session import wait_for

_SOURCE = """
#include <array>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <variant>
#include <vector>
struct Shape { std::string name = "a"; std::vector<double> sides{1, 2, 4.5}; };
struct Bad { int code; };
int main() {
  Shape shape;
  std::map<std::string, int> by_name{{"one", 1}, {"two words", 2}};
  std::vector<int> many(5000, 7), empty;
  std::optional<double> some = 2.5, none;
  std::variant<int, std::string> either = std::string("b");
  std::array<int, 3> grid{1, 2, 3};
  int s = many.size() + shape.sides.size() + by_name.size() + grid[0] + some.has_value() + none.has_value();
  try { throw std::runtime_error("a mistake"); } catch (const std::exception&) {}
  try { throw 42; } catch (int) {}
  try { throw std::string("words"); } catch (const std::string&) {}
  try { throw Bad{7}; } catch (const Bad&) {}
  try { throw std::vector<std::string>{"x"}; } catch (...) {}
  return s + either.index();
}
"""


_BOTH = pytest.mark.parametrize("compiler", [None, LIBCXX], ids=["libstdc++", "libc++"])


@_BOTH
def test_what_holds_values_says_them(tmp_path, compiler):
    with stopped_in(tmp_path, _SOURCE, 17, "lldb", compiler=compiler) as (session, states):
        frame = states[-1].frames[0].id
        scope = next(each for each in session.scopes(frame).result(20) if each.name == "Locals")
        held = {each.name: each for each in session.variables(scope.ref).result(20)}
        values = {name: each.value for name, each in held.items()}
        entry = session.variables(held["by_name"].ref).result(20)[1]
        watched = session.evaluate(part_of("by_name", entry.name) + ".second", frame, "watch").result(20).value
        cast = session.evaluate("*(const int *)&grid", frame, "watch").result(20).value

    assert values["shape"] == '{name:"a", sides:{1, 2, 4.5}}'
    assert values["by_name"] == '{["one"] = 1, ["two words"] = 2}'
    assert (values["many"], values["empty"]) == ("5000 elements {7, 7, 7, 7, 7, 7...}", "{}")
    assert (values["some"], values["none"], values["grid"]) == ("2.5", "no value", "{1, 2, 3}")
    assert values["either"] == '"b"'
    assert (entry.expression, watched, cast) == ("", "2", "1")


@_BOTH
def test_a_stop_where_an_exception_is_thrown_says_which(tmp_path, compiler):
    with stopped_in(tmp_path, _SOURCE, 17, "lldb", compiler=compiler) as (session, states):
        session._filters.toggle("cpp_throw")
        session.set_exception_filters()
        wait_for(lambda: session._sent_filters == ["cpp_throw"], 20)
        said = []
        for _each in range(5):
            before = states[-1].stop
            session.resume()
            wait_for(lambda: states[-1].status == "paused" and states[-1].stop != before, 30)
            said.append(states[-1].text.partition(": ")[2])

    assert said == ["std::runtime_error: a mistake", "int: 42", 'std::string: "words"', "Bad: {code:7}", "std::vector<std::string>"]
