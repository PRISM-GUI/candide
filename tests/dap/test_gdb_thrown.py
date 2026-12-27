"""With a real gdb: what a C++ exception is, where it is thrown."""

from real_debuggers import stopped_in
from test_dap_session import wait_for

_SOURCE = """
#include <stdexcept>
#include <string>
struct Bad { int code; };
struct Own : std::logic_error { Own() : std::logic_error("caf\\u00e9 \\"q\\"") {} };
int main() {
  int s = 0;
  try { throw std::runtime_error("a mistake"); } catch (const std::exception&) {}
  try { throw 42; } catch (int) {}
  try { throw std::string("words"); } catch (const std::string&) {}
  try { throw Bad{7}; } catch (const Bad&) {}
  try { throw Own{}; } catch (const Own&) {}
  return s;
}
"""


def test_one_that_goes_on_or_is_caught_is_the_same(tmp_path):
    source = """
#include <stdexcept>
int main() {
  int s = 0;
  try { try { throw std::runtime_error("a mistake"); } catch (...) { throw; } } catch (...) {}
  return s;
}
"""
    with stopped_in(tmp_path, source, 3) as (session, states):
        for each in ("rethrow", "catch"):
            session._filters.toggle(each)
        session.set_exception_filters()
        wait_for(lambda: sorted(session._sent_filters or ()) == ["catch", "rethrow"], 20)
        for _each in range(3):
            before = states[-1].stop
            session.resume()
            wait_for(lambda: states[-1].status == "paused" and states[-1].stop != before, 30)
            assert states[-1].text.startswith("Paused at a.cpp:5: std::runtime_error"), states[-1].text


def test_a_stop_where_an_exception_is_thrown_says_which(tmp_path):
    with stopped_in(tmp_path, _SOURCE, 6) as (session, states):
        session._filters.toggle("throw")
        session.set_exception_filters()
        wait_for(lambda: session._sent_filters == ["throw"], 20)
        said = []
        for _each in range(5):
            before = states[-1].stop
            session.resume()
            wait_for(lambda: states[-1].status == "paused" and states[-1].stop != before, 30)
            said.append(states[-1].text)

    assert said == [
        "Paused at a.cpp:8: std::runtime_error: a mistake",
        "Paused at a.cpp:9: int: 42",
        'Paused at a.cpp:10: std::string: "words"',
        "Paused at a.cpp:11: Bad: {code = 7}",
        'Paused at a.cpp:12: Own: caf\u00e9 "q"',
    ]
