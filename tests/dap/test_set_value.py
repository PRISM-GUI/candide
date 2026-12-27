"""Changing a value with the real gdb and lldb."""

import sys

import pytest
from real_debuggers import stopped_in, wait_for

from candide.core.breakpoints import Breakpoints
from candide.core.debugger import DebugState
from candide.dap.session import DebugSession

SOURCE = """\
#include <string>
#include <vector>
struct Point { int x; double y; };
enum Mode { slow, fast };
int main() {
  int total = 1; Point at{1, 2.5}; Point* there = &at; Mode mode = slow; bool on = false;
  std::vector<int> several{1, 2, 3}; int plain[3] = {4, 5, 6}; std::string name = "abc"; const char* text = "abc"; float half = 0.5f;
  return total + at.x + several[0] + plain[1] + int(name.size()) + mode + on + int(half) + text[0];
}
"""
_IN_VARIABLES = [
    (["total"], "5", "5"), (["at", "x"], "7", "7"), (["at", "y"], "1.25", "1.25"), (["there", "y"], "4.5", "4.5"), (["mode"], "fast", "fast"), (["on"], "true", "true"),
    (["several", "[1]"], "9", "9"), (["plain", "[2]"], "8", "8"), (["half"], "1.5", "1.5"),
]  # fmt: skip


def _row(session, frame, path):
    """What holds it, and its row."""
    holder, found = session.scopes(frame).result(20)[0].ref, None
    for name in path:
        if found is not None:
            holder = found.ref
        rows = session.variables(holder).result(20)
        if [row.name for row in rows] == ["value"]:  # gdb's row for what a pointer leads to
            holder = rows[0].ref
            rows = session.variables(holder).result(20)
        found = next((row for row in rows if row.name.strip("[]") == name.strip("[]")), None)
        assert found is not None, (name, rows)
    return holder, found


@pytest.mark.parametrize("debugger", ["gdb", "lldb"])
def test_a_value_is_changed_where_it_is_listed_and_in_a_watch(tmp_path, debugger):
    with stopped_in(tmp_path, SOURCE, 7, debugger) as (session, states):
        frame = states[-1].frames[0].id
        said = {}
        for path, value, _now in _IN_VARIABLES:
            holder, row = _row(session, frame, path)
            answer = session.set_value(row.expression or path[-1], value, frame, holder, row.name).result(20)
            said[" ".join(path)] = (answer, _row(session, frame, path)[1].value)
        assert said == {" ".join(path): (now, now) for path, _value, now in _IN_VARIABLES}
        assert session.set_value("there->x", "11", frame).result(20) == "11" == session.evaluate("at.x", frame, "watch").result(20).value
        assert _row(session, frame, ["at", "x"])[1].value == "11"  # the same place, by another name
        session.evaluate("total = 12", frame, "typed").result(20)
        assert _row(session, frame, ["total"])[1].value == "12"
        with pytest.raises(Exception) as why:
            session.set_value("total", "nothing_like_that", frame, _row(session, frame, ["total"])[0], "total").result(20)
        assert "nothing_like_that" in str(why.value)
        assert session.evaluate("total", frame, "watch").result(20).value == "12"


def test_a_value_of_a_python_program_is_changed(tmp_path):
    pytest.importorskip("debugpy")
    (tmp_path / "a.py").write_text("class At:\n    pass\nat = At(); at.x = 1\nmany = {'one': 1}; row = [1, 2]; total = 2\nprint(total)\n")
    breakpoints, states = Breakpoints(), [DebugState()]
    breakpoints.toggle("a.py", 4)
    launch = {"request": "launch", "program": str(tmp_path / "a.py"), "python": [sys.executable], "console": "internalConsole"}
    session = DebugSession([sys.executable, "-m", "debugpy.adapter"], tmp_path, None, launch, breakpoints, tmp_path, states.append, lambda _said: None)
    session.start()
    try:
        wait_for(lambda: states[-1].status in ("paused", "ended"), 60)
        frame, said = states[-1].frames[0].id, {}
        for path, value in ((["total"], "'five'"), (["at", "x"], "2 + 2"), (["many", "'one'"], "None"), (["row", "1"], "[]")):
            holder, row = _row(session, frame, path)
            answer = session.set_value(row.expression or path[-1], value, frame, holder, row.name).result(20)
            said[path[-1]] = (answer, _row(session, frame, path)[1].value)
        assert said == {"total": ("'five'",) * 2, "x": ("4",) * 2, "'one'": ("None",) * 2, "1": ("[]",) * 2}
        assert session.set_value("total", "8", frame).result(20) == "8" == session.evaluate("total", frame, "watch").result(20).value
    finally:
        session.stop()
