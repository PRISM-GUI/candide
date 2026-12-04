import json
import os
import pathlib
import sys
import time

import pytest

from candide.core.breakpoints import Breakpoints
from candide.core.debugger import Frame, Scope, Variable
from candide.dap.client import DapClient, DapError
from candide.dap.session import DebugSession

FAKE = [sys.executable, str(pathlib.Path(__file__).with_name("fake_adapter.py"))]


def wait_for(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


class Rig:
    def __init__(self, tmp_path, argv=None):
        self.root = tmp_path
        self.log = tmp_path / "dap.log"
        self.breakpoints = Breakpoints()
        self.states = []
        self.output = []
        self.session = DebugSession(
            argv or FAKE,
            tmp_path,
            {"FAKE_DAP_LOG": str(self.log)},
            {"request": "launch", "type": "python", "program": str(tmp_path / "a.py"), "justMyCode": True},
            self.breakpoints,
            tmp_path,
            self.states.append,
            self.output.extend,
        )

    @property
    def requests(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def commands(self):
        return [request["command"] for request in self.requests]

    def last(self):
        return self.states[-1]

    def wait_status(self, status):
        wait_for(lambda: self.states and self.last().status == status)


@pytest.fixture
def rig(tmp_path):
    made = []

    def make(**kwargs):
        made.append(Rig(tmp_path, **kwargs))
        return made[0]

    yield make
    for each in made:
        each.session.stop()


def test_the_client_answers_a_request_with_its_body_and_an_error_with_an_exception(tmp_path):
    client = DapClient(FAKE, tmp_path, None, lambda *_: None, lambda: None)
    try:
        assert client.request("initialize", {}).result(10)["supportsConfigurationDoneRequest"] is True
        with pytest.raises(DapError, match="unsupported"):
            client.request("nonsense").result(10)
    finally:
        client.close()


def test_the_client_closing_ends_the_adapter(tmp_path):
    client = DapClient(FAKE, tmp_path, None, lambda *_: None, lambda: None)
    client.request("initialize", {}).result(10)

    client.close()

    assert client.process.poll() is not None


def test_starting_sends_the_launch_then_every_breakpoint_then_configuration_done(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.breakpoints.toggle("b.py", 4)

    r.session.start()
    r.wait_status("paused")

    assert r.commands() == [
        "initialize", "launch", "setBreakpoints", "setBreakpoints", "configurationDone",
        "stackTrace",
    ]
    first, second = [q["arguments"] for q in r.requests if q["command"] == "setBreakpoints"]
    assert first == {"source": {"path": str(r.root / "a.py")}, "breakpoints": [{"line": 2}]}
    assert second["source"] == {"path": str(r.root / "b.py")} and second["breakpoints"] == [{"line": 5}]
    launch = next(q["arguments"] for q in r.requests if q["command"] == "launch")
    assert launch == {"program": str(r.root / "a.py"), "justMyCode": True}


def test_a_stop_shows_the_frames_with_workspace_paths_and_zero_based_lines(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)

    r.session.start()
    r.wait_status("paused")

    assert r.last().text == "Paused at a.py:2 (breakpoint)"
    assert r.last().frames == (Frame(1000, "main", "a.py", 1), Frame(1001, "<module>", "a.py", 98))
    assert [state.status for state in r.states] == ["starting", "running", "paused"]


def test_the_program_output_goes_to_the_output_callback(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.output == ["hello"]


def test_scopes_and_variables_are_fetched_one_level_at_a_time(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.scopes(1000).result(10) == [Scope("Locals", 10)]
    assert r.session.variables(10).result(10) == [
        Variable("x", "1", "int", 0),
        Variable("point", "Point", "Point", 11),
    ]
    assert r.session.variables(11).result(10) == [Variable("y", "2", "int", 0)]


def test_a_breakpoint_changed_while_the_program_runs_is_sent_for_that_file(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    before = r.commands().count("setBreakpoints")

    r.breakpoints.set_lines("a.py", [6, 7])
    r.session.set_breakpoints("a.py")

    wait_for(lambda: r.commands().count("setBreakpoints") == before + 1)
    last = [q["arguments"] for q in r.requests if q["command"] == "setBreakpoints"][-1]
    assert last == {"source": {"path": str(r.root / "a.py")}, "breakpoints": [{"line": 7}, {"line": 8}]}


def test_continue_runs_the_program_to_its_end(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.resume() is True
    r.wait_status("ended")

    request = next(q for q in r.requests if q["command"] == "continue")
    assert request["arguments"] == {"threadId": 1}
    assert r.last().text == "Debug ended (code 0)"
    assert r.last().frames == ()


@pytest.mark.parametrize(
    "method, command, line",
    [("step_over", "next", 3), ("step_into", "stepIn", 3), ("step_out", "stepOut", 3)],
)
def test_a_step_sends_its_request_for_the_stopped_thread_and_stops_again(rig, method, command, line):
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("paused")

    assert getattr(r.session, method)() is True

    wait_for(lambda: r.last().status == "paused" and r.last().text.startswith("Paused at a.py:3"))
    request = next(q for q in r.requests if q["command"] == command)
    assert request["arguments"] == {"threadId": 1}
    assert r.last().text == f"Paused at a.py:{line} (step)"


def test_stepping_while_the_program_runs_does_nothing(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session.resume()
    r.wait_status("ended")

    assert r.session.step_over() is False
    assert "next" not in r.commands()


def test_pause_asks_the_last_stopped_thread(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session.step_over()
    wait_for(lambda: len([s for s in r.states if s.status == "paused"]) == 2)

    r.session.pause()

    wait_for(lambda: len([s for s in r.states if s.status == "paused"]) == 3)
    assert next(q for q in r.requests if q["command"] == "pause")["arguments"] == {"threadId": 1}


def test_stop_disconnects_ends_the_debuggee_and_the_adapter(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    r.session.stop()

    disconnect = next(q for q in r.requests if q["command"] == "disconnect")
    assert disconnect["arguments"] == {"terminateDebuggee": True}
    assert r.last().status == "ended" and r.last().text == "Debug stopped"
    wait_for(lambda: r.session.adapter_gone)


def test_an_adapter_that_dies_ends_the_session(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_DIE", "1")
    r = rig()

    r.session.start()
    r.wait_status("ended")

    assert r.last().text == "Debug failed: the debug adapter has ended"


def test_a_launch_the_adapter_refuses_says_why(rig):
    r = rig()
    r.session = DebugSession(
        FAKE, r.root, {"FAKE_DAP_LOG": str(r.log)}, {"program": "missing"}, r.breakpoints, r.root,
        r.states.append, r.output.extend,
    )

    r.session.start()
    r.wait_status("ended")

    assert r.last().text == "Debug failed: no such program"
    r.session.stop()
