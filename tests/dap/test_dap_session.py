import json
import os
import pathlib
import queue
import socket
import sys
import threading
import time
from concurrent.futures import Future
from functools import partial
from types import SimpleNamespace

import psutil
import pytest
from conftest import process_alive as _alive

from candide.core.ansi import COLOUR_ENV
from candide.core.breakpoints import Breakpoints
from candide.core.exception_filters import ExceptionFilters
from candide.core.debugger import EvalResult, Frame, Instruction, Scope, ThreadInfo, Variable
from candide.dap import session as dap_session
from candide.dap.client import DapClient
from candide.dap.connection import DapError
from candide.dap.instructions import NoInstructions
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
    def __init__(self, tmp_path, argv=None, env=None, launch=None, **more):
        self.root = tmp_path
        self.log = tmp_path / "dap.log"
        self.breakpoints = Breakpoints()
        self.filters = ExceptionFilters()
        self.states = []
        self.output = []
        self.session = DebugSession(
            argv or FAKE,
            tmp_path,
            {"FAKE_DAP_LOG": str(self.log), **(env or {})},
            launch or {"request": "launch", "type": "python", "program": str(tmp_path / "a.py"), "justMyCode": True},
            self.breakpoints,
            tmp_path,
            self.states.append,
            self.output.extend,
            exception_filters=self.filters,
            **more,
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


@pytest.mark.skipif(sys.platform == "win32", reason="there, what it starts is in its job")
def test_the_server_that_a_debugger_started_in_a_session_of_its_own_ends_with_it(tmp_path):
    """As gdb does with that of a board, which it talks to by a pipe: QEMU went on for ever, with a whole processor."""
    server = "import time; time.sleep(60)"
    adapter = f"import subprocess, sys, time; print(subprocess.Popen([sys.executable, '-c', {server!r}], start_new_session=True).pid, file=sys.stderr, flush=True); time.sleep(60)"
    client = DapClient([sys.executable, "-c", adapter], tmp_path, None, lambda *_: None, lambda: None)
    wait_for(lambda: client._stderr)
    started = psutil.Process(int(client._stderr[0]))
    client.close(0.5)
    assert not started.is_running() or started.status() == psutil.STATUS_ZOMBIE


@pytest.mark.skipif(sys.platform == "win32", reason="there, what it starts is in its job")
def test_what_that_server_started_ends_too(tmp_path):
    """A shell between gdb and the emulator ends at the first signal, and leaves the emulator to itself."""
    adapter = "import subprocess, time; subprocess.Popen(['sh', '-c', 'sleep 60 | cat'], start_new_session=True); time.sleep(60)"
    client = DapClient([sys.executable, "-c", adapter], tmp_path, None, lambda *_: None, lambda: None)
    below = lambda: psutil.Process(client.process.pid).children(recursive=True)
    wait_for(lambda: len(below()) == 3)
    started = below()
    client.close(0.5)
    assert not [each for each in started if each.is_running() and each.status() != psutil.STATUS_ZOMBIE]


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
        "threads", "stackTrace",
    ]
    first, second = [q["arguments"] for q in r.requests if q["command"] == "setBreakpoints"]
    assert first == {"source": {"path": str(r.root / "a.py")}, "breakpoints": [{"line": 2}]}
    assert second["source"] == {"path": str(r.root / "b.py")} and second["breakpoints"] == [{"line": 5}]
    launch = next(q["arguments"] for q in r.requests if q["command"] == "launch")
    assert launch == {"program": str(r.root / "a.py"), "justMyCode": True, "env": COLOUR_ENV}


def test_a_stop_shows_the_frames_with_workspace_paths_and_zero_based_lines(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)

    r.session.start()
    r.wait_status("paused")

    assert r.last().text == "Paused at a.py:2 (breakpoint)"
    assert r.last().frames == (Frame(1000, "main", "a.py", 1, 1), Frame(1001, "<module>", "a.py", 98, 1))
    assert [state.status for state in r.states] == ["starting", "running", "paused"]


def test_the_program_output_goes_to_the_output_callback(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.output == ["hello"]


@pytest.mark.parametrize("env", [{}, {"FAKE_DAP_COUNTS": "1"}])
def test_scopes_and_variables_are_fetched_one_level_at_a_time(rig, env):
    r = rig(env=env)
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


def _asked(r, command):
    return next(q["arguments"] for q in r.requests if q["command"] == command)


GRANULAR = {"FAKE_DAP_CAPS": "supportsSteppingGranularity"}
DISASSEMBLING = {"FAKE_DAP_CAPS": "supportsDisassembleRequest", "FAKE_DAP_POINTER": "0x401136", "FAKE_DAP_START": "0x401136"}


def test_a_step_by_instruction_says_the_granularity_when_the_adapter_can(rig):
    r = rig(env=GRANULAR)
    r.session.start()
    r.wait_status("paused")

    assert r.session.steps_by_instruction is True
    assert r.session.step_over(by_instruction=True) is True

    wait_for(lambda: "next" in r.commands())
    assert _asked(r, "next") == {"threadId": 1, "granularity": "instruction"}


def test_a_step_by_instruction_is_a_plain_step_when_the_adapter_cannot(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.steps_by_instruction is False
    assert r.session.step_into(by_instruction=True) is True

    wait_for(lambda: "stepIn" in r.commands())
    assert _asked(r, "stepIn") == {"threadId": 1}


def test_a_step_that_is_not_by_instruction_says_no_granularity(rig):
    r = rig(env=GRANULAR)
    r.session.start()
    r.wait_status("paused")

    assert r.session.step_into() is True

    wait_for(lambda: "stepIn" in r.commands())
    assert _asked(r, "stepIn") == {"threadId": 1}


def test_a_frame_says_where_it_is_in_machine_code(rig):
    r = rig(env={"FAKE_DAP_POINTER": "0x401136"})
    r.session.start()
    r.wait_status("paused")

    assert r.last().frames[0].instruction_pointer == "0x401136"
    assert r.last().frames[1].instruction_pointer == ""


def test_a_frame_that_says_nothing_of_it_has_no_instruction_pointer(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.last().frames[0].instruction_pointer == ""


def test_the_instructions_round_a_frame_come_back_with_their_place(rig):
    r = rig(env=DISASSEMBLING)
    r.session.start()
    r.wait_status("paused")

    assert r.session.has_instructions is True
    found = r.session.instructions(r.last().frames[0], 2, 3).result(10)

    assert _asked(r, "disassemble") == {
        "memoryReference": "0x401136", "instructionOffset": -2, "instructionCount": 6, "resolveSymbols": True,
    }
    assert found == [
        Instruction(0x401136, "mov eax, 0x401136", "main", "a.py", 12, True),
        Instruction(0x40113A, "mov eax, 0x40113a", "", "a.py", 12, False),
        Instruction(0x40113E, "mov eax, 0x40113e", "", "a.py", 13, False),
        Instruction(0x401142, "mov eax, 0x401142", "", "a.py", 13, False),
    ]


def test_a_frame_that_does_not_say_where_it_is_cannot_be_disassembled(rig):
    r = rig(env={"FAKE_DAP_CAPS": "supportsDisassembleRequest"})
    r.session.start()
    r.wait_status("paused")

    with pytest.raises(NoInstructions, match="does not say where"):
        r.session.instructions(r.last().frames[0], 1, 1).result(10)


def test_an_adapter_that_disassembles_nothing_has_no_instructions(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.has_instructions is False


def test_pause_inside_a_library_shows_the_line_of_the_project_that_called_it(rig, tmp_path, tmp_path_factory, monkeypatch):
    library = tmp_path_factory.mktemp("lib") / "sleep.py"
    library.write_text("\n")
    (tmp_path / "a.py").write_text("\n")
    monkeypatch.setenv("FAKE_DAP_SOURCE", str(library))
    monkeypatch.setenv("FAKE_DAP_CALLED_BY_IT", "1")
    r = rig()
    r.session.start()
    r.wait_status("paused")
    assert r.last().first == 0 and r.last().text.startswith(f"Paused at {library}")  # a breakpoint there is where one wants to be

    r.session.pause()

    wait_for(lambda: "(pause)" in r.last().text)
    assert r.last().first == 1 and r.last().text.startswith("Paused at a.py:99")


def test_pause_shows_a_thread_that_waits_when_none_ran(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_ALL_WAIT", "1")
    monkeypatch.setenv("FAKE_DAP_THREADS", "2")
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session.pause()
    wait_for(lambda: "(pause)" in r.last().text)
    assert r.last().thread == 2 and [frame.name for frame in r.last().frames] == ["work", "run"]


def test_a_long_value_is_listed_to_its_end_by_an_adapter_that_gives_a_part(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    many = r.session.evaluate("many", 1000, "watch").result(10)
    assert many.size == 5000
    assert [each.value for each in r.session.variables(many.ref).result(10)] == [str(n) for n in range(2000)]  # as of any value
    assert len(r.session.variables(many.ref, 100_000).result(10)) == 5000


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


BOARD = {"request": "attach", "program": "a.elf", "target": "| a server"}


@pytest.mark.parametrize("launch", [None, BOARD])
def test_a_launch_refused_once_configured_ends_the_session(rig, launch):
    r = rig(launch=launch, env={"FAKE_DAP_LATE_REFUSAL": "no such program"})
    r.session.start()
    r.wait_status("ended")
    assert r.last().failed and r.last().text == "Debug failed: no such program"


def test_a_server_that_had_no_program_ends_the_session(rig):
    r = rig(launch=BOARD, env={"FAKE_DAP_NOTHING_THERE": "1"})
    r.session.start()
    r.wait_status("ended")
    assert r.last().failed and "did not reach the program" in r.last().text


def test_the_answer_may_come_before_the_program_is_told_of(rig):
    r = rig(launch=BOARD, env={"FAKE_DAP_EVENTS_AFTER": "0.5"})
    r.session.start()
    wait_for(lambda: r.last().status in ("paused", "ended"))
    assert r.last().status == "paused"


def test_a_program_that_was_attached_to_is_paused_before_it_is_left(rig):
    r = rig(launch=BOARD, env={"FAKE_DAP_STAY": "1"})
    r.session.start()
    r.wait_status("paused")
    r.session.resume()
    r.wait_status("running")

    r.session.stop()

    assert r.commands()[-2:] == ["pause", "disconnect"] and r.last().status == "ended"


def test_a_program_that_was_attached_to_is_left_running(rig):
    r = rig(launch=BOARD)
    r.session.start()
    r.wait_status("paused")

    r.session.stop()

    assert next(q for q in r.requests if q["command"] == "disconnect")["arguments"] == {"terminateDebuggee": False}


def test_an_adapter_that_dies_ends_the_session(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_DIE", "1")
    r = rig()

    r.session.start()
    r.wait_status("ended")

    assert r.last().text == "Debugger stopped unexpectedly (code 3)"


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


def _pids(path):
    return [int(line) for line in path.read_text().split()] if path.exists() else []


def _all_gone(pids, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not any(_alive(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return False


def test_stopping_while_the_adapter_is_still_starting_leaves_nothing_running(rig, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_DAP_SLEEP", "1")
    monkeypatch.setenv("FAKE_DAP_CHILD", str(tmp_path / "pids"))
    r = rig()

    r.session.start()
    r.session.stop()

    wait_for(lambda: r.session.adapter_gone, 5)
    time.sleep(2)  # what a leaked start-up would have launched by now
    assert _all_gone(_pids(tmp_path / "pids"))
    assert r.last().text == "Debug stopped"


def test_a_session_stopped_before_it_starts_never_starts(rig):
    r = rig()

    r.session.stop()
    r.session.start()

    time.sleep(1)
    assert r.commands() == []
    assert r.last().text == "Debug stopped"


def test_stopping_a_paused_session_ends_the_debuggee_too(rig, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_DAP_CHILD", str(tmp_path / "pids"))
    r = rig()
    r.session.start()
    r.wait_status("paused")
    pids = _pids(tmp_path / "pids")
    assert pids and all(_alive(pid) for pid in pids)

    r.session.stop()

    assert _all_gone(pids)


@pytest.mark.parametrize(
    "refused, method, text",
    [
        ("next", "step_over", "Step over failed: refused"),
        ("stepIn", "step_into", "Step into failed: refused"),
        ("stepOut", "step_out", "Step out failed: refused"),
        ("continue", "resume", "Continue failed: refused"),
    ],
)
def test_a_refused_step_leaves_the_session_paused_with_the_error(rig, monkeypatch, refused, method, text):
    monkeypatch.setenv("FAKE_DAP_REFUSE", refused)
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("paused")

    assert getattr(r.session, method)() is True

    wait_for(lambda: r.last().status == "paused" and r.last().text == text)
    assert r.last().frames == (Frame(1000, "main", "a.py", 1, 1), Frame(1001, "<module>", "a.py", 98, 1))
    assert r.session.ended is False


def test_a_refused_pause_is_reported_and_the_session_goes_on(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "pause")
    r = rig()
    r.session.start()
    r.wait_status("paused")

    r.session.pause()

    wait_for(lambda: r.last().text == "Pause failed: refused")
    assert r.last().status == "paused" and r.session.ended is False
    assert r.session.resume() is True
    r.wait_status("ended")


def test_breakpoints_the_adapter_refuses_do_not_end_the_session(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "setBreakpoints")
    r = rig()
    r.breakpoints.toggle("a.py", 1)

    r.session.start()
    r.wait_status("paused")

    assert r.session.ended is False


def test_a_stack_the_adapter_cannot_give_still_shows_the_stop(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE", "stackTrace")
    r = rig()

    r.session.start()
    r.wait_status("paused")

    assert r.last().frames == () and r.last().text.startswith("Paused")
    assert r.session.ended is False


def test_an_adapter_dying_in_the_middle_of_the_session_is_reported_as_a_crash(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_DIE_ON_PAUSE", "1")
    r = rig()
    r.session.start()
    r.wait_status("paused")

    r.session.pause()

    r.wait_status("ended")
    assert r.last().text == "Debugger stopped unexpectedly (code 4)"


def test_a_refusal_that_says_why_only_in_its_body_shows_that(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_REFUSE_IN_BODY", "launch")
    r = rig()

    r.session.start()
    r.wait_status("ended")

    assert r.last().text == "Debug failed: personality set failed"


def test_an_adapter_that_dies_shows_the_last_lines_it_wrote_to_stderr(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_DIE", "1")
    monkeypatch.setenv("FAKE_DAP_STDERR", "first\nsecond\nlast words\n")
    r = rig()

    r.session.start()
    r.wait_status("ended")

    assert r.last().text == "Debugger stopped unexpectedly (code 3): last words"
    assert r.output == ["debug adapter: first", "debug adapter: second", "debug adapter: last words"]


def test_a_stack_that_cannot_be_read_leaves_the_session_paused_with_the_error(rig, monkeypatch):
    monkeypatch.setenv("FAKE_DAP_BAD_STACK", "1")
    r = rig()

    r.session.start()
    r.wait_status("paused")

    assert r.last().frames == ()
    assert r.last().text.startswith("Paused (breakpoint): the stack could not be read:")
    assert r.session.resume() is True
    r.wait_status("ended")


def test_a_note_does_not_overwrite_a_state_that_changed_while_it_was_made(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    lock = _InterleavingLock(r.session._status_lock)
    r.session._status_lock = lock

    lock.after_next_release = lambda: r.session._publish("running", "Running")
    r.session._note("a message")

    assert r.last().status == "running"


class _InterleavingLock:
    """A lock that, once, runs `after_next_release` right after the next time it is released:
    another thread's change landing between two steps of the code under test."""

    def __init__(self, lock):
        self._lock = lock
        self.after_next_release = None

    def __enter__(self):
        return self._lock.__enter__()

    def __exit__(self, *error):
        self._lock.__exit__(*error)
        action, self.after_next_release = self.after_next_release, None
        if action is not None:
            action()


def test_evaluate_asks_the_adapter_in_a_frame_with_a_context_and_returns_value_type_and_reference(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.evaluate("point", 1000, "hover").result(10) == EvalResult("Point", "Point", 11)

    request = next(q for q in r.requests if q["command"] == "evaluate")
    assert request["arguments"] == {"expression": "point", "frameId": 1000, "context": "hover"}


def test_a_refused_evaluate_is_a_dap_error_with_the_adapters_message(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    with pytest.raises(DapError, match="NameError"):
        r.session.evaluate("boom", 1000, "repl").result(10)


SETS_VARIABLE = {"FAKE_DAP_CAPS": "supportsSetVariable"}


def test_a_value_is_changed_where_it_is_when_the_adapter_can(rig):
    r = rig(env=SETS_VARIABLE)
    r.session.start()
    r.wait_status("paused")

    assert r.session.set_value("x", "5", 1000, 10, "x").result(10) == "5"

    assert _asked(r, "setVariable") == {"variablesReference": 10, "name": "x", "value": "5"}
    assert "setExpression" not in r.commands()
    assert r.session.variables(10).result(10)[0].value == "5"  # what the program says now


def test_a_row_that_is_no_variable_of_a_container_is_set_by_its_expression(rig):
    r = rig(env={"FAKE_DAP_CAPS": "supportsSetVariable,supportsSetExpression"})
    r.session.start()
    r.wait_status("paused")

    assert r.session.set_value("x", "5", 1000).result(10) == "5"

    assert _asked(r, "setExpression") == {"expression": "x", "value": "5", "frameId": 1000}
    assert "setVariable" not in r.commands()


def test_lldb_changes_a_value_by_evaluating_the_assignment(rig):
    r = rig(helper="lldb")
    r.session.start()
    r.wait_status("paused")

    assert r.session.set_value("x", "10", 1000).result(10) == "10"

    assert _asked(r, "evaluate") == {"expression": "x = 10", "frameId": 1000, "context": "watch"}


def test_a_debugger_that_changes_nothing_says_which_values_it_changes(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    with pytest.raises(ValueError, match="this debugger only changes the values listed in Variables"):
        r.session.set_value("x", "5", 1000).result(10)


def test_a_value_the_adapter_refuses_says_why(rig):
    r = rig(env=SETS_VARIABLE)
    r.session.start()
    r.wait_status("paused")

    with pytest.raises(DapError, match="no variable total here"):
        r.session.set_value("total", "5", 1000, 11, "total").result(10)


def test_a_program_that_is_not_paused_has_no_value_to_change(rig):
    r = rig(env={**SETS_VARIABLE, "FAKE_DAP_STAY": "1"})
    r.session.start()
    r.wait_status("paused")

    r.session.resume()
    r.wait_status("running")

    with pytest.raises(ValueError, match="the program is not paused"):
        r.session.set_value("x", "5", 1000, 10, "x").result(10)
    assert "setVariable" not in r.commands()


def test_what_is_left_of_a_crash_has_no_value_to_change(rig):
    r = rig(launch={"request": "attach", "coreFile": "a.core"}, env=SETS_VARIABLE)
    r.session.start()
    r.wait_status("paused")

    with pytest.raises(ValueError, match="this program has ended: its values cannot be changed"):
        r.session.set_value("x", "5", 1000, 10, "x").result(10)
    assert "setVariable" not in r.commands()


ALL = "supportsConditionalBreakpoints,supportsHitConditionalBreakpoints,supportsLogPoints"


def _sent(r, index=-1):
    return [q["arguments"] for q in r.requests if q["command"] == "setBreakpoints"][index]


def test_conditions_hit_counts_and_log_messages_are_sent_when_the_adapter_supports_them(rig):
    r = rig(env={"FAKE_DAP_CAPS": ALL})
    r.breakpoints.edit("a.py", 1, condition="i == 3")
    r.breakpoints.edit("a.py", 2, hit_condition=">= 2")
    r.breakpoints.edit("a.py", 3, log_message="i is {i}")

    r.session.start()
    r.wait_status("paused")

    assert _sent(r)["breakpoints"] == [
        {"line": 2, "condition": "i == 3"},
        {"line": 3, "hitCondition": ">= 2"},
        {"line": 4, "logMessage": "i is {i}"},
    ]


def test_what_the_adapter_does_not_support_is_sent_as_a_plain_breakpoint_and_said_once(rig):
    r = rig(env={"FAKE_DAP_CAPS": "supportsConditionalBreakpoints"})
    r.breakpoints.edit("a.py", 1, condition="i == 3")
    r.breakpoints.edit("a.py", 2, hit_condition=">= 2")
    r.breakpoints.edit("a.py", 3, log_message="i is {i}")
    r.session.start()
    r.wait_status("paused")

    r.breakpoints.edit("a.py", 4, log_message="again")
    r.session.set_breakpoints("a.py")
    wait_for(lambda: r.commands().count("setBreakpoints") == 2)

    assert _sent(r, 0)["breakpoints"] == [
        {"line": 2, "condition": "i == 3"},
        {"line": 3},
        {"line": 4},
    ]
    said = [state.text for state in r.states if "does not support" in state.text]
    assert said == [
        "The debug adapter does not support hit counts: set as plain breakpoints",
        "The debug adapter does not support log points: set as plain breakpoints",
    ]


def test_a_disabled_breakpoint_is_not_sent(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.breakpoints.edit("a.py", 2, enabled=False)

    r.session.start()
    r.wait_status("paused")

    assert _sent(r)["breakpoints"] == [{"line": 2}]


def test_disabling_the_last_breakpoint_of_a_file_sends_an_empty_list(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("paused")

    r.breakpoints.edit("a.py", 1, enabled=False)
    r.session.set_breakpoints("a.py")

    wait_for(lambda: r.commands().count("setBreakpoints") == 2)
    assert _sent(r)["breakpoints"] == []


def test_a_request_equal_to_the_last_one_is_not_sent_again(rig):
    r = rig()
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("paused")

    r.session.set_breakpoints("a.py")
    r.session.set_breakpoints("a.py")
    r.session.pause()
    wait_for(lambda: "pause" in r.commands())

    assert r.commands().count("setBreakpoints") == 1


def test_a_line_the_adapter_moved_moves_the_breakpoint(rig):
    r = rig(env={"FAKE_DAP_MOVE": "2:4"})
    r.breakpoints.edit("a.py", 1, condition="x")

    r.session.start()
    r.wait_status("paused")

    wait_for(lambda: r.breakpoints.lines("a.py") == [3])
    assert r.breakpoints.get("a.py", 3).condition == "x"


def test_a_breakpoint_the_adapter_cannot_set_is_unverified_with_its_message(rig):
    r = rig(env={"FAKE_DAP_UNVERIFIED": "2"})
    r.breakpoints.toggle("a.py", 1)
    r.breakpoints.toggle("a.py", 2)

    r.session.start()
    r.wait_status("paused")

    wait_for(lambda: r.breakpoints.marks("a.py") == [(1, "breakpoint-disabled"), (2, "breakpoint")])
    assert "no code on this line" in r.breakpoints.get("a.py", 1).describe()


@pytest.mark.parametrize("helper", ["gdb", "lldb"])
def test_a_program_without_any_of_the_breakpoints_says_so_once(rig, helper, monkeypatch):
    monkeypatch.setattr(dap_session, "_SETTLED", 0.1)
    r = rig(env={"FAKE_DAP_UNVERIFIED": "2", "FAKE_DAP_RUNS": "0.8"}, helper=helper)
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("ended")
    assert [line for line in r.output if "no breakpoint is in the program" in line] == [f"debug adapter: {dap_session._NOWHERE}"]


@pytest.mark.parametrize(("env", "line", "helper"), [({}, 1, "gdb"), ({"FAKE_DAP_LATE_VERIFY": "1"}, 1, "gdb"), ({}, None, "gdb"), ({"FAKE_DAP_UNVERIFIED": "2"}, 1, "python")])
def test_a_program_that_may_stop_is_not_said_to_lack_the_breakpoints(rig, env, line, helper, monkeypatch):
    monkeypatch.setattr(dap_session, "_SETTLED", 0.1)
    r = rig(env={**env, "FAKE_DAP_RUNS": "0.5"}, helper=helper)
    if line is not None:
        r.breakpoints.toggle("a.py", line)
    r.session.start()
    r.wait_status("ended")
    assert not any("no breakpoint" in each for each in r.output)


def test_what_gdb_says_before_it_read_the_program_is_left_out(rig):
    waits = "\u274c\ufe0f No source file named /a/b.cpp.\n", "Breakpoint 1 (-source /a/b.cpp -line 8) pending.\n", 'Function "rust_panic" not defined.\n'
    r = rig()
    for said in (*waits, "No symbol table is loaded.\n"):
        r.session._event("output", {"category": "stdout", "output": said})
    r.session._program_seen.set()
    r.session._event("output", {"category": "stdout", "output": waits[1]})
    assert r.output == ["No symbol table is loaded.", waits[1].strip()]


def test_a_breakpoint_event_verifies_a_pending_breakpoint(rig):
    r = rig(env={"FAKE_DAP_LATE_VERIFY": "1"})
    r.breakpoints.toggle("a.py", 1)
    kinds = []
    r.breakpoints.observe(lambda path, _lines: kinds.append(r.breakpoints.marks(path)[0][1]))

    r.session.start()
    r.wait_status("paused")

    wait_for(lambda: kinds[-1:] == ["breakpoint"])
    assert kinds == ["breakpoint-disabled", "breakpoint"]
    assert r.breakpoints.get("a.py", 1).message == ""


def test_the_adapters_console_output_goes_to_the_output_callback(rig):
    r = rig(env={"FAKE_DAP_CONSOLE": "i is 3"})
    r.session.start()
    r.wait_status("paused")

    assert r.output == ["hello", "i is 3"]


REFUSED_TRACING = ("Could not trace the inferior process.\n", "ptrace: Operation not permitted.\n")


def test_a_debugger_the_system_does_not_let_trace_says_what_helps(rig):
    r = rig()
    for said in (*REFUSED_TRACING, *REFUSED_TRACING):
        r.session._event("output", {"category": "stderr", "output": said})

    assert r.output.count(dap_session._NO_TRACING_SAID) == 1  # said once, in the Run panel
    assert r.last().text == dap_session._NO_TRACING_SAID  # and in the status bar

    r.session.start()
    r.wait_status("paused")
    r.session.resume()
    r.wait_status("ended")
    assert r.last().text == f"Debug ended (code 0): {dap_session._NO_TRACING_SAID}"


def test_a_program_that_stopped_is_traced_whatever_it_prints(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session._event("output", {"category": "stdout", "output": REFUSED_TRACING[1]})
    assert dap_session._NO_TRACING_SAID not in r.output


def test_a_program_whose_output_says_nothing_of_tracing_is_left_alone(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session.resume()
    r.wait_status("ended")

    assert dap_session._NO_TRACING_SAID not in r.output
    assert r.last().text == "Debug ended (code 0)"


def test_a_program_with_one_thread_stops_with_that_one_thread(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.last().threads == (ThreadInfo(1, "MainThread", True),)
    assert r.last().thread == 1
    assert {frame.thread for frame in r.last().frames} == {1}


def test_a_stop_lists_every_thread_and_the_frames_of_the_stopped_one(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2"})
    r.session.start()
    r.wait_status("paused")

    assert r.last().threads == (ThreadInfo(1, "MainThread", True), ThreadInfo(2, "Worker", True))
    assert [frame.name for frame in r.last().frames] == ["main", "<module>"]
    stack_requests = [q["arguments"]["threadId"] for q in r.requests if q["command"] == "stackTrace"]
    assert stack_requests == [1]


def test_another_threads_frames_are_read_when_asked_for(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2"})
    r.session.start()
    r.wait_status("paused")

    frames = r.session.frames(2).result(10)

    assert frames == (Frame(2000, "work", "a.py", 6, 2), Frame(2001, "run", "a.py", 29, 2))


def test_when_only_one_thread_stopped_the_others_are_running(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2", "FAKE_DAP_ONE_STOPPED": "1"})
    r.session.start()
    r.wait_status("paused")

    assert r.last().threads == (ThreadInfo(1, "MainThread", True), ThreadInfo(2, "Worker", False))


def test_a_move_acts_on_the_thread_it_is_given(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2"})
    r.session.start()
    r.wait_status("paused")

    assert r.session.step_over(2) is True

    wait_for(lambda: "next" in r.commands())
    assert next(q["arguments"] for q in r.requests if q["command"] == "next") == {"threadId": 2}


def test_the_unsupported_note_comes_after_running_and_is_also_written_to_the_output(rig):
    r = rig()
    r.breakpoints.edit("a.py", 1, log_message="x")

    r.session.start()
    r.wait_status("paused")

    texts = [state.text for state in r.states]
    note = "The debug adapter does not support log points: set as plain breakpoints"
    assert texts.index(note) > texts.index("Running")
    assert f"debug adapter: {note}" in r.output


def test_a_move_for_a_thread_that_runs_goes_to_the_stopped_thread(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2", "FAKE_DAP_ONE_STOPPED": "1"})
    r.session.start()
    r.wait_status("paused")

    assert r.session.step_over(2) is True

    wait_for(lambda: "next" in r.commands())
    assert next(q["arguments"] for q in r.requests if q["command"] == "next") == {"threadId": 1}


def test_a_thread_that_stopped_earlier_stays_stopped_when_another_one_stops(rig):
    r = rig(env={"FAKE_DAP_THREADS": "2", "FAKE_DAP_ONE_STOPPED": "1", "FAKE_DAP_STEP_THREAD": "2"})
    r.session.start()
    r.wait_status("paused")

    r.session.step_over()
    wait_for(lambda: r.last().status == "paused" and r.last().thread == 2)

    assert r.last().threads == (ThreadInfo(1, "MainThread", True), ThreadInfo(2, "Worker", True))


FILTERS = {"FAKE_DAP_FILTERS": "raised:Raised Exceptions:0,uncaught:Uncaught Exceptions:1"}


def _sent_filters(r):
    return [q["arguments"]["filters"] for q in r.requests if q["command"] == "setExceptionBreakpoints"]


def test_the_adapters_exception_filters_are_offered_and_the_ones_on_are_sent_before_configuration_done(rig):
    r = rig(env=FILTERS)

    r.session.start()
    r.wait_status("paused")

    assert [(each.id, each.label, each.default) for each in r.filters.offered()] == [
        ("raised", "Raised Exceptions", False),
        ("uncaught", "Uncaught Exceptions", True),
    ]
    commands = r.commands()
    assert commands.index("setExceptionBreakpoints") < commands.index("configurationDone")
    assert _sent_filters(r) == [["uncaught"]]


def test_an_adapter_without_filters_is_sent_none_and_offers_none(rig):
    r = rig()

    r.session.start()
    r.wait_status("paused")

    assert r.filters.offered() == []
    assert "setExceptionBreakpoints" not in r.commands()


def test_a_choice_made_before_the_session_overrides_the_default(rig):
    r = rig(env=FILTERS)
    r.filters.restore({"uncaught": False, "raised": True})

    r.session.start()
    r.wait_status("paused")

    assert _sent_filters(r) == [["raised"]]


def test_changing_a_filter_while_the_program_is_stopped_sends_them_again(rig):
    r = rig(env=FILTERS)
    r.session.start()
    r.wait_status("paused")

    r.filters.toggle("raised")
    r.session.set_exception_filters()

    wait_for(lambda: len(_sent_filters(r)) == 2)
    assert _sent_filters(r)[-1] == ["raised", "uncaught"]


PANIC = {"panic": {"label": "Rust panics", "function": "rust_panic"}}


def _functions_sent(r):
    return [[each["name"] for each in q["arguments"]["breakpoints"]] for q in r.requests if q["command"] == "setFunctionBreakpoints"]


def test_a_panic_stops_in_the_function_it_calls_beside_the_adapters_own_filters(rig):
    r = rig(env={**FILTERS, "FAKE_DAP_CAPS": "supportsFunctionBreakpoints", "FAKE_DAP_HIT": "900"}, stops=PANIC)
    r.session.start()
    r.wait_status("paused")

    assert [(each.id, each.label, each.default) for each in r.filters.offered()][0] == ("panic", "Rust panics", True)
    assert _functions_sent(r) == [["rust_panic"]] and _sent_filters(r) == [["uncaught"]]
    assert "(panic)" in r.last().text

    r.filters.toggle("panic")
    r.session.set_exception_filters()

    wait_for(lambda: len(_functions_sent(r)) == 2)
    assert _functions_sent(r)[-1] == [] and _sent_filters(r) == [["uncaught"]]


def test_an_adapter_without_function_breakpoints_offers_no_panics(rig):
    r = rig(stops=PANIC)
    r.session.start()
    r.wait_status("paused")

    assert r.filters.offered() == []
    assert not {"setFunctionBreakpoints", "setExceptionBreakpoints"} & {*r.commands()}


def test_an_exception_stop_shows_the_id_and_description_the_adapter_gives(rig):
    r = rig(env={"FAKE_DAP_EXCEPTION": "1", "FAKE_DAP_CAPS": "supportsExceptionInfoRequest"})

    r.session.start()
    r.wait_status("paused")

    assert r.last().exception == "ValueError: boom"
    assert r.last().text == "Paused at a.py:1 (exception): ValueError: boom"
    assert "exceptionInfo" in r.commands()


def test_without_the_exception_info_request_the_stopped_events_text_is_shown(rig):
    r = rig(env={"FAKE_DAP_EXCEPTION": "1"})

    r.session.start()
    r.wait_status("paused")

    assert r.last().exception == "ValueError (from the event)"
    assert "exceptionInfo" not in r.commands()


def test_a_long_exception_is_shortened_to_one_line(rig):
    long = "bad\nvalue " + "x" * 400
    r = rig(env={"FAKE_DAP_EXCEPTION": "1", "FAKE_DAP_CAPS": "supportsExceptionInfoRequest", "FAKE_DAP_EXCEPTION_TEXT": long})

    r.session.start()
    r.wait_status("paused")

    assert len(r.last().exception) <= 120
    assert r.last().exception.startswith("ValueError: bad value xxx")
    assert "\n" not in r.last().exception


def test_a_stop_that_is_no_exception_shows_none_and_going_on_clears_it(rig):
    r = rig(env={"FAKE_DAP_EXCEPTION": "1", "FAKE_DAP_STAY": "1"})
    r.session.start()
    r.wait_status("paused")
    assert r.last().exception

    r.session.resume()
    r.wait_status("running")

    assert r.last().exception == ""


def test_a_stop_that_is_a_breakpoint_has_no_exception(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.last().exception == ""


def test_restart_is_sent_when_the_adapter_supports_it_and_the_program_stops_again(rig):
    r = rig(env={"FAKE_DAP_CAPS": "supportsRestartRequest"})
    r.breakpoints.toggle("a.py", 1)
    r.session.start()
    r.wait_status("paused")
    stops = r.last().stop

    assert r.session.restart() is True

    wait_for(lambda: r.last().status == "paused" and r.last().stop > stops)
    assert r.commands().count("restart") == 1
    assert r.commands().count("initialize") == 1


def test_restart_is_refused_when_the_adapter_cannot_do_it(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    assert r.session.restart() is False
    assert "restart" not in r.commands()


def _setting(r):
    return [q["arguments"]["breakpoints"] for q in r.requests if q["command"] == "setBreakpoints"]


def test_run_to_cursor_stops_at_the_line_and_the_temporary_breakpoint_is_gone_after(rig):
    r = rig(env={"FAKE_DAP_RUN_TO_BREAKS": "1"})
    r.breakpoints.toggle("a.py", 0)
    r.session.start()
    r.wait_status("paused")

    assert r.session.run_to("a.py", 5) is True

    wait_for(lambda: r.last().status == "paused" and r.last().text.startswith("Paused at a.py:6"))
    wait_for(lambda: len(_setting(r)) == 3)
    assert _setting(r) == [[{"line": 1}], [{"line": 1}, {"line": 6}], [{"line": 1}]]
    assert r.breakpoints.lines("a.py") == [0]


def test_the_temporary_breakpoint_is_removed_when_another_breakpoint_is_hit_first(rig):
    r = rig(env={"FAKE_DAP_RUN_TO_BREAKS": "1"})
    r.breakpoints.toggle("a.py", 0)
    r.breakpoints.toggle("a.py", 3)
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("a.py", 8)

    wait_for(lambda: r.last().status == "paused" and r.last().text.startswith("Paused at a.py:4"))
    wait_for(lambda: len(_setting(r)) == 3)
    assert _setting(r)[-1] == [{"line": 1}, {"line": 4}]
    assert r.breakpoints.lines("a.py") == [0, 3]


def test_run_to_cursor_in_a_file_without_breakpoints_clears_that_file_afterwards(rig):
    r = rig(env={"FAKE_DAP_RUN_TO_BREAKS": "1"})
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("b.py", 9)

    wait_for(lambda: len(_setting(r)) == 2)
    assert _setting(r) == [[{"line": 10}], []]


def test_run_to_cursor_does_nothing_while_the_program_runs(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")
    r.session.resume()
    r.wait_status("ended")

    assert r.session.run_to("a.py", 5) is False


def test_a_program_that_exits_with_a_code_is_a_failure(rig):
    r = rig(env={"FAKE_DAP_EXIT_CODE": "3"})
    r.session.start()
    r.wait_status("paused")

    r.session.resume()
    r.wait_status("ended")

    assert (r.last().text, r.last().failed) == ("Debug ended (code 3)", True)


def test_a_program_that_exits_with_zero_is_no_failure(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    r.session.resume()
    r.wait_status("ended")

    assert r.last().failed is False


RESTARTABLE = {"FAKE_DAP_CAPS": "supportsRestartRequest"}


def test_a_refused_restart_leaves_the_session_paused_where_it_was(rig):
    r = rig(env={**RESTARTABLE, "FAKE_DAP_REFUSE": "restart"})
    r.session.start()
    r.wait_status("paused")
    frames = r.last().frames

    r.session.restart()

    wait_for(lambda: "Restart failed" in r.last().text)
    assert (r.last().status, r.last().frames) == ("paused", frames)
    assert r.session.step_over() is True


def test_the_stop_is_shown_even_when_dropping_the_temporary_breakpoint_fails(rig, monkeypatch):
    r = rig(env={"FAKE_DAP_RUN_TO_BREAKS": "1"})
    r.session.start()
    r.wait_status("paused")
    real, calls = r.session._send_breakpoints, []

    def flaky(path):
        calls.append(path)
        if len(calls) == 2:
            raise TimeoutError("the adapter did not answer")
        return real(path)

    monkeypatch.setattr(r.session, "_send_breakpoints", flaky)
    stops = r.last().stop
    r.session.run_to("a.py", 5)

    wait_for(lambda: len(calls) == 2 and r.last().status == "paused" and r.last().stop > stops)
    wait_for(lambda: "not removed" in r.last().text)
    assert r.last().frames[0].line == 5


def test_a_refused_temporary_breakpoint_does_not_continue(rig):
    r = rig(env={"FAKE_DAP_REFUSE": "setBreakpoints"})
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("a.py", 5)

    wait_for(lambda: "refused" in r.last().text)
    assert "continue" not in r.commands()
    assert r.last().status == "paused"


def test_a_refused_continue_drops_the_temporary_breakpoint(rig):
    r = rig(env={"FAKE_DAP_REFUSE": "continue"})
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("a.py", 5)

    wait_for(lambda: len(_setting(r)) == 2)
    assert _setting(r)[-1] == []


def test_restarting_drops_a_pending_temporary_breakpoint(rig):
    r = rig(env={**RESTARTABLE, "FAKE_DAP_HOLD": "1"})
    r.session.start()
    r.wait_status("paused")
    r.session._temporary = ("a.py", 5)

    r.session.restart()

    wait_for(lambda: "restart" in r.commands())
    assert r.session._temporary is None


def test_a_second_run_to_cursor_in_another_file_drops_the_first_ones_breakpoint(rig):
    r = rig(env={"FAKE_DAP_STAY": "1"})
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("a.py", 5)
    wait_for(lambda: r.last().status == "running")
    r.session._submit(r.session._job, "x", r.session._run_to, "b.py", 9)

    wait_for(lambda: len(_setting(r)) == 4)
    assert [q["arguments"]["source"]["path"][-4:] for q in r.requests if q["command"] == "setBreakpoints"] == ["a.py", "a.py", "b.py", "b.py"]
    assert _setting(r)[1] == []


def test_a_temporary_breakpoint_the_adapter_moves_does_not_move_a_disabled_saved_one(rig):
    r = rig(env={"FAKE_DAP_RUN_TO_BREAKS": "1", "FAKE_DAP_MOVE": "6:9"})
    r.breakpoints.toggle("a.py", 0)
    r.breakpoints.edit("a.py", 5, enabled=False)
    r.session.start()
    r.wait_status("paused")

    r.session.run_to("a.py", 5)

    wait_for(lambda: r.last().status == "paused" and r.last().text.startswith("Paused at a.py:9"))
    assert r.breakpoints.lines("a.py") == [0, 5]


def test_an_exception_id_that_is_no_text_still_shows_the_stop(rig):
    r = rig(env={"FAKE_DAP_EXCEPTION": "1", "FAKE_DAP_CAPS": "supportsExceptionInfoRequest", "FAKE_DAP_BAD_EXCEPTION_INFO": "1"})

    r.session.start()
    r.wait_status("paused")

    assert r.last().exception == "7: ['a']"


def test_a_stale_exit_code_from_before_a_restart_is_forgotten(rig):
    r = rig(env={**RESTARTABLE, "FAKE_DAP_NO_EXITED": "1"})
    r.session.start()
    r.wait_status("paused")
    r.session._event("exited", {"exitCode": 5})
    stops = r.last().stop

    r.session.restart()
    wait_for(lambda: r.last().status == "paused" and r.last().stop > stops)
    r.session.resume()
    r.wait_status("ended")

    assert (r.last().text, r.last().failed) == ("Debug ended", False)


def test_a_terminated_event_that_says_restart_does_not_end_the_session(rig):
    r = rig()
    r.session.start()
    r.wait_status("paused")

    r.session._event("terminated", {"restart": True})
    time.sleep(0.2)

    assert r.last().status == "paused"


def test_a_failed_start_ends_the_session_as_a_failure(rig):
    r = rig()
    r.session = DebugSession(
        FAKE, r.root, {"FAKE_DAP_LOG": str(r.log)}, {"program": "missing"}, r.breakpoints, r.root,
        r.states.append, r.output.extend,
    )
    r.session.start()
    r.wait_status("ended")

    assert r.last().failed is True


def test_an_adapter_that_dies_is_a_failure(rig):
    r = rig(env={"FAKE_DAP_DIE": "1"})
    r.session.start()
    r.wait_status("ended")

    assert r.last().failed is True


def test_a_filter_id_too_long_to_be_saved_is_not_offered(rig):
    r = rig(env={"FAKE_DAP_FILTERS": f"{'x' * 300}:Long:0,raised:Raised:0"})
    r.session.start()
    r.wait_status("paused")

    assert [each.id for each in r.filters.offered()] == ["raised"]


def test_dap_output_chunks_join_into_lines(rig):
    r = rig()
    r.session._event("output", {"category": "stdout", "output": "ab"})
    r.session._event("output", {"category": "stdout", "output": "c\nd"})
    assert r.output == ["abc"]
    r.session._event("output", {"category": "stdout", "output": "\n"})
    assert r.output == ["abc", "d"]


def test_a_partial_line_is_written_when_the_program_ends(tmp_path):
    written = []
    session = None

    def on_output(lines):
        if not session.ended:
            written.extend(lines)

    session = DebugSession(
        FAKE, tmp_path, {"FAKE_DAP_LOG": str(tmp_path / "dap.log")},
        {"request": "launch", "type": "python", "program": "a.py"},
        Breakpoints(), tmp_path, lambda state: None, on_output,
    )
    session._event("output", {"category": "stdout", "output": "prompt> "})
    session._event("terminated", {})
    wait_for(lambda: session.ended)
    assert written == ["prompt> "]


def test_launch_env_has_colour():
    from candide.dap.session import _launch_request

    _, arguments = _launch_request({"request": "launch", "env": {"A": "1", "PY_COLORS": "0"}})
    assert arguments["env"] == {**COLOUR_ENV, "A": "1", "PY_COLORS": "0"}
    assert _launch_request({"request": "launch"})[1]["env"] == COLOUR_ENV


def test_a_list_env_of_a_launch_file_is_left_alone():
    from candide.dap.session import _launch_request

    assert _launch_request({"env": ["K=V"]})[1]["env"] == ["K=V"]
    assert _launch_request({"env": [{"name": "K", "value": "V"}]})[1]["env"] == [{"name": "K", "value": "V"}]


def test_output_is_delivered_in_order_across_threads(tmp_path):
    delivered, gate, first_in = [], threading.Event(), threading.Event()

    def on_output(lines):
        if not first_in.is_set():
            first_in.set()
            gate.wait(5)
        delivered.extend(lines)

    session = DebugSession(
        FAKE, tmp_path, None, {"request": "launch", "type": "python", "program": "a.py"},
        Breakpoints(), tmp_path, lambda state: None, on_output,
    )
    reader = threading.Thread(target=session._event, args=("output", {"category": "stdout", "output": "a\n"}))
    reader.start()
    first_in.wait(5)
    flusher = threading.Thread(target=session._announce, args=("b",))
    flusher.start()
    flusher.join(0.3)
    assert delivered == []  # the second line waits for the first one's delivery to end
    gate.set()
    reader.join(5)
    flusher.join(5)
    assert delivered == ["a", "debug adapter: b"]


def test_an_adapter_has_its_program_started_in_a_terminal(tmp_path):
    def debug(in_terminal, asked="a.py"):
        log = tmp_path / f"{in_terminal is None} {asked}.log"
        launch = {"request": "launch", "program": "a.py", "console": "integratedTerminal", "cwd": str(tmp_path)}
        session = DebugSession(
            FAKE, tmp_path, {"FAKE_DAP_LOG": str(log), "FAKE_DAP_TERMINAL": asked}, launch, Breakpoints(), tmp_path, lambda _state: None, lambda _lines: None,
            in_terminal=in_terminal,
        )
        session.start()
        try:
            wait_for(lambda: log.exists() and "runInTerminal answered" in log.read_text())
        finally:
            session.stop()
        said = {line["command"]: line["arguments"] for line in map(json.loads, log.read_text().splitlines())}
        return said["initialize"]["supportsRunInTerminalRequest"], said["runInTerminal answered"]["success"]

    started = []
    assert debug(lambda *program: started.append(program)) == (True, True)
    assert started == [(["a.py", "two words"], tmp_path, {"A": "1"})]
    assert debug(lambda *program: started.append(program), asked="another") == (True, False) and len(started) == 1
    assert debug(None) == (False, False)  # nobody asked for a terminal: nothing is run for the adapter


def _a_socket_can_be_a_programs_stream() -> bool:
    """Whether a socket can be number 0 and 1 of a program, which the adapter below makes of it."""
    there, elsewhere = socket.socketpair()
    try:
        os.dup2(there.fileno(), elsewhere.fileno())
    except OSError:
        return False
    finally:
        there.close()
        elsewhere.close()
    return True


@pytest.mark.skipif(not _a_socket_can_be_a_programs_stream(), reason="a socket is no number of a file here")
def test_an_adapter_that_calls_back_over_the_network(tmp_path):
    called = threading.Event()
    calls = tmp_path / "calls.py"
    calls.write_text(
        "import os, runpy, socket, sys\n"
        "print('not an answer', flush=True)\n"
        "there = socket.create_connection(('127.0.0.1', int(sys.argv[1].rpartition(':')[2])))\n"
        "os.dup2(there.fileno(), 0), os.dup2(there.fileno(), 1)\n"
        f"runpy.run_path({FAKE[1]!r}, run_name='__main__')\n"
    )
    client = DapClient([sys.executable, str(calls), "--client-addr=127.0.0.1:{port}"], tmp_path, None, lambda *_: None, called.set)
    try:
        assert client.request("initialize", {}).result(10) is not None
        assert "not an answer" in client.stderr_tail()
    finally:
        client.close()
    assert called.wait(5)


def test_one_that_never_calls_back_has_ended(tmp_path):
    client = DapClient([sys.executable, "-c", "import sys; sys.exit('no {port}')"], tmp_path, None, lambda *_: None, lambda: None)
    with pytest.raises(DapError):
        client.request("initialize", {}).result(10)
    client.close()


def test_only_the_adapter_itself_may_call_back(tmp_path):
    calls = tmp_path / "calls.py"
    calls.write_text(
        "import json, pathlib, socket, sys, time\n"
        "while not pathlib.Path('stranger').exists(): time.sleep(0.01)\n"
        "there = socket.create_connection(('127.0.0.1', int(sys.argv[1])))\n"
        "said = json.dumps({'type': 'event', 'event': 'mine'}).encode()\n"
        "there.sendall(b'Content-Length: %d\\r\\n\\r\\n' % len(said) + said)\n"
        "there.recv(1)\n"
    )
    events = queue.Queue()
    client = DapClient([sys.executable, str(calls), "{port}"], tmp_path, None, lambda name, _body: events.put(name), lambda: None)
    try:
        with socket.create_connection(client._listener.getsockname()) as stranger:
            said = json.dumps({"type": "event", "event": "a stranger's"}).encode()
            stranger.sendall(b"Content-Length: %d\r\n\r\n" % len(said) + said)
            (tmp_path / "stranger").touch()
            assert events.get(timeout=15) == "mine"
    finally:
        client.close()


@pytest.mark.parametrize(
    "said, shown",
    [
        ("signal: signal SIGSEGV: address not mapped to object (fault address=0x0)", "SIGSEGV: address not mapped to object (fault address=0x0)"),
        ("signal SIGABRT", "SIGABRT, it ended itself: see what it printed"),
        ("EXC_BAD_ACCESS (code=1, address=0x0)", "EXC_BAD_ACCESS (code=1, address=0x0), it used memory that is not its own"),
        ("signal strength too low", "signal strength too low"),
    ],
)
def test_a_signal_is_said_with_what_it_means(rig, said, shown):
    session = rig().session
    assert session._exception_text({"text": said}, None) == shown


@pytest.mark.parametrize("known, said", [
    ({"$_siginfo.si_signo": "11"}, "SIGSEGV"), ({"(unsigned int)$_siginfo.ExceptionCode": "3221225477"}, "SIGSEGV"),
    ({"(unsigned int)$_siginfo.ExceptionCode": "0xc0000409"}, "SIGABRT"), ({}, ""),
])
def test_the_signal_is_read_on_linux_and_on_windows(known, said):
    def evaluate(expression, _frame, _how):
        answer = Future()
        answer.set_result(SimpleNamespace(value=known.get(expression, "void")))
        return answer

    session = SimpleNamespace(evaluate=evaluate)
    session._number = partial(DebugSession._number, session)
    assert DebugSession._signal_text(session, 1).split(",")[0] == said
