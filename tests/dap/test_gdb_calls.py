"""With a real gdb: expressions that call functions of the program."""

import shutil
import subprocess

import pytest

from candide.core.breakpoints import Breakpoints
from candide.core.debugger import DebugState
from candide.dap.connection import DapError
from candide.dap.session import DebugSession
from test_dap_session import wait_for

_SOURCE = """
#include <cstring>
#include <stdexcept>
struct A { int n; int get() const { return n; } int boom() const { throw std::runtime_error("no"); } };
int length(const char* text) { return std::strlen(text); }
int main() {
  A a{3}; A* none = nullptr; int s = 4;
  s += a.get();
  return s + length("ab") + (none ? none->get() + a.boom() : 0);
}
"""


@pytest.fixture
def paused(tmp_path):
    if not shutil.which("gdb") or not shutil.which("g++"):
        pytest.skip("needs gdb and g++")
    (tmp_path / "a.cpp").write_text(_SOURCE)
    subprocess.run(["g++", "-g", "-O0", "a.cpp", "-o", "a"], cwd=tmp_path, check=True)
    breakpoints, states, output = Breakpoints(), [DebugState()], []
    breakpoints.toggle("a.cpp", 7)
    launch = {"request": "launch", "program": str(tmp_path / "a")}
    session = DebugSession(
        ["gdb", "--quiet", "-nx", "--interpreter=dap"], tmp_path, None, launch, breakpoints, tmp_path, states.append, output.extend, helper="gdb"
    )
    session.start()
    try:
        wait_for(lambda: states[-1].status in ("paused", "ended"), 60)
        if states[-1].status == "ended":
            pytest.skip(f"no program can be debugged here: {states[-1].text}")
        yield session, states
    finally:
        session.stop()


def test_calls_leave_the_program_where_it_is(paused):
    session, states = paused
    frame, before = states[-1].frames[0].id, len(states)

    assert session.evaluate("a.get()", frame, "watch").result(20).value == "3"
    assert session.evaluate('length("four")', frame, "watch").result(20).value == "4"
    for bad in ("none->get()", "a.boom()"):
        with pytest.raises(DapError):
            session.evaluate(bad, frame, "watch").result(20)
    assert session.evaluate("s", frame, "typed").result(20).value.strip() == "4"
    assert session.evaluate("info line", frame, "typed").result(20).value.startswith("Line 8")

    assert len(states) == before and states[-1].text == "Paused at a.cpp:8 (breakpoint)"
    session.step_over()
    wait_for(lambda: states[-1].text == "Paused at a.cpp:9 (step)", 20)


def test_a_breakpoint_in_what_an_expression_calls_stops_there(paused):
    session, states = paused
    session._breakpoints.toggle("a.cpp", 3)
    session.set_breakpoints("a.cpp")
    with pytest.raises(DapError):
        session.evaluate("a.get()", states[-1].frames[0].id, "typed").result(20)

    wait_for(lambda: states[-1].text == "Paused at a.cpp:4 (breakpoint)", 20)
    assert session.evaluate("n", states[-1].frames[0].id, "watch").result(20).value == "3"
