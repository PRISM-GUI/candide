"""An adapter that is a server, with a connection for each process of the program."""

import pathlib
import socket
import stat
import subprocess
import sys

import psutil
import pytest
from test_dap_session import Rig, wait_for

needs_sockets = pytest.mark.skipif(not hasattr(socket, "AF_UNIX"), reason="refused there")
FAKE_SERVER = [sys.executable, str(pathlib.Path(__file__).with_name("fake_server_adapter.py")), "{server}"]


@pytest.fixture
def started(tmp_path):
    made = []

    def start(**env):
        rig = Rig(tmp_path, argv=FAKE_SERVER, env=env)
        made.append(rig)
        rig.breakpoints.toggle("a.js", 3)
        rig.session.start()
        return rig

    yield start
    for rig in made:
        rig.session.stop()


def _who(rig, thread=None):
    """The variable of the process whose frame is on top."""
    frames = rig.last().frames if thread is None else rig.session.frames(thread).result(10)
    [scope] = rig.session.scopes(frames[0].id).result(10)
    [variable] = rig.session.variables(scope.ref).result(10)
    return variable.value


def _both_stopped(rig):
    wait_for(lambda: sum(line["command"] == "configurationDone" for line in rig.requests) == 3)
    wait_for(lambda: rig.states and rig.last().status == "paused" and sum(thread.stopped for thread in rig.last().threads) == 2)


@needs_sockets
def test_each_process_has_its_stack_and_its_variables(started):
    rig = started()
    _both_stopped(rig)
    names = {thread.name: thread.id for thread in rig.last().threads}
    assert {name: _who(rig, thread) for name, thread in names.items()} == {"process 1": "1", "process 2": "2"}
    shown = _who(rig)
    assert rig.last().frames[0].name == f"main of {shown}" and (rig.last().frames[0].path, rig.last().frames[0].line) == ("a.js", 3)


@needs_sockets
def test_a_step_is_of_the_process_that_is_shown(started):
    rig = started()
    _both_stopped(rig)
    shown = _who(rig)
    rig.session.step_over()
    wait_for(lambda: rig.last().status == "paused" and rig.last().frames[0].line == 4)
    assert _who(rig) == shown and [line["of"] for line in rig.requests if line["command"] == "next"] == [int(shown)]


@needs_sockets
def test_to_continue_is_for_every_process(started):
    rig = started()
    _both_stopped(rig)
    rig.session.resume()
    rig.wait_status("ended")
    assert {"1 is done", "2 is done"} <= {line.strip() for line in rig.output} and not any("Debugger attached" in line for line in rig.output)


@needs_sockets
def test_a_breakpoint_holds_once_a_process_says_so(started):
    rig = started()
    _both_stopped(rig)
    rig.breakpoints.toggle("a.js", 7)
    rig.session.set_breakpoints("a.js")
    wait_for(lambda: rig.breakpoints.marks("a.js") == [(3, "breakpoint"), (7, "breakpoint")])
    told = [(line["of"], [each["line"] for each in line["arguments"]["breakpoints"]]) for line in rig.requests if line["command"] == "setBreakpoints"]
    assert {(of, tuple(lines)) for of, lines in told} == {(of, lines) for of in (0, 1, 2) for lines in ((4,), (4, 8))}


@needs_sockets
def test_only_processes_of_the_program_are_debugged(started):
    rig = started(FAKE_JS_BOGUS="1", FAKE_JS_PROCESSES="1")
    rig.wait_status("paused")
    wait_for(lambda: sum(line["command"] == "startDebugging" for line in rig.requests) == 2)
    assert [line["arguments"] for line in rig.requests if line["command"] == "startDebugging"] == [True, False]
    assert [line["arguments"].get("program") for line in rig.requests if line["command"] == "launch"] == [str(rig.root / "a.py"), None]


@needs_sockets
def test_it_listens_where_only_the_user_can_reach_it(started):
    rig = started(FAKE_JS_PROCESSES="1")
    rig.wait_status("paused")
    place = pathlib.Path(rig.session._client.process.args[-1])
    assert stat.S_ISSOCK(place.stat().st_mode) and stat.S_IMODE(place.parent.stat().st_mode) == 0o700
    assert not psutil.Process(rig.session._client.process.pid).net_connections("inet")


def test_without_such_a_socket_nothing_is_started(started, monkeypatch):
    monkeypatch.delattr(socket, "AF_UNIX", raising=False)  # a Windows Python may have none to take away
    monkeypatch.setattr(subprocess, "Popen", lambda *_args, **_how: pytest.fail("it was started"))
    rig = started()
    rig.wait_status("ended")
    assert "not debugged on Windows yet" in rig.last().text and rig.requests == []


@needs_sockets
def test_a_server_that_does_not_start(tmp_path):
    rig = Rig(tmp_path, argv=[sys.executable, "-c", "import sys; sys.exit('no node here')", "{server}"])
    rig.session.start()
    rig.wait_status("ended")
    assert any("no node here" in line for line in rig.output) or "no node here" in rig.last().text
