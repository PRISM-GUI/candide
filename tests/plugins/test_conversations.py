"""An agent writes to a program it started, and to the board."""

import os
import threading
import time

import pytest

from candide.core import serial_port
from candide.core.commands import CALLER
from candide.core.core import open_workspace

_ASKS = """
name = input("Name: ")
print("Hello", name)
while (line := input("> ")) != "quit":
    print("you said", line)
raise SystemExit(4)
"""


@pytest.fixture
def core(tmp_path):
    (tmp_path / "asks.py").write_text(_ASKS)
    core = open_workspace(tmp_path)
    before = CALLER.set(7)
    yield core
    CALLER.reset(before)
    core.commands.run("run.stop")
    core.close()


def _started(core, program="asks.py"):
    said = core.commands.run("run.start", program=program)
    assert said.startswith("It runs, as run "), said
    return int(said.split("run ")[1].split(":")[0])


def test_a_program_is_answered_line_after_line(core):
    run, send = _started(core), core.commands.run
    assert "> Name:" in send("run.send", run=run, wait_for="Name:")
    assert "> Hello Ada" in send("run.send", run=run, text="Ada", wait_for="Hello *")
    said = send("run.send", run=run, text="one")  # until it is silent
    assert "you said one" in said and "Hello" not in said
    missed = send("run.send", run=run, text="two", wait_for="three", seconds=0.5)
    assert "'three' did not come in 0.5 s" in missed and "you said two" in missed
    assert "ended: exited with code 4" in send("run.send", run=run, text="quit", wait_for="never", seconds=20)
    assert "you said two" in send("run.output", run=run) and "exited with code 4" in send("run.output")


def test_it_is_the_agents_that_started_it_and_stops_with_the_others(core):
    run = _started(core)
    other = CALLER.set(8)
    try:
        with pytest.raises(ValueError, match="no program you started"):
            core.commands.run("run.send", run=run, text="x")
    finally:
        CALLER.reset(other)
    assert core.commands.run("run.stop") == "stopped"
    assert "ended" in core.commands.run("run.send", run=run, text="x", wait_for="never", seconds=10)


def test_what_does_not_start_says_so_and_few_run_at_once(core, monkeypatch):
    assert not core.commands.run("run.start", program="notes.txt").startswith("It runs")
    monkeypatch.setattr("candide.plugins.conversations._MOST_AT_ONCE", 1)
    _started(core)
    with pytest.raises(ValueError, match="end one"):
        core.commands.run("run.start", program="asks.py")


def test_starting_asks_and_the_question_says_what_follows(core):
    infos = {info.name: info for info in core.commands.list()}
    assert infos["run.start"].needs_approval({"program": "asks.py"}) and "without asking" in infos["run.start"].shown({"program": "asks.py"})["then"]
    assert not infos["run.send"].needs_approval({"run": 1}) and infos["serial.send"].insists({"text": "x"})


@pytest.fixture
def board(core):
    """Answers each line with what it was, in capitals, after a prompt."""
    ours, theirs = os.openpty()
    device = os.ttyname(theirs)
    stop = threading.Event()

    def answer():
        rest = b""
        while not stop.is_set():
            try:
                rest += os.read(ours, 100)
            except OSError:
                return
            while b"\r" in rest:
                line, _, rest = rest.partition(b"\r")
                os.write(ours, line.upper() + b"\r\n# ")

    threading.Thread(target=answer, daemon=True).start()
    core.serial.open(device, 115200)
    end = time.monotonic() + 10
    while core.serial.state and time.monotonic() < end:
        time.sleep(0.02)
    yield core, device
    stop.set()
    core.serial.close()
    os.close(theirs)
    os.close(ours)


@pytest.mark.skipif(not serial_port._POSIX, reason="no termios there")
def test_the_board_answers_what_the_user_allowed(board):
    core, device = board
    info = next(info for info in core.commands.list() if info.name == "serial.send")
    given = {"text": "led on", "wait_for": "LED *", "seconds": 10}
    assert info.shown(given) == {"port": device, "text": "led on", "then sends": "CR"}
    assert "> LED ON" in core.commands.run("serial.send", **given)
    with pytest.raises(PermissionError):  # once
        core.commands.run("serial.send", **given)
    info.shown(given)
    with pytest.raises(PermissionError):
        core.commands.run("serial.send", **{**given, "text": "erase"})


def test_without_an_open_port_nothing_is_asked(core):
    info = next(info for info in core.commands.list() if info.name == "serial.send")
    with pytest.raises(ValueError, match="Board panel"):
        info.shown({"text": "x"})


def test_a_program_that_starts_late_can_still_be_written_to(core, monkeypatch):
    monkeypatch.setattr("candide.plugins.conversations._STARTS_SECONDS", 0.0)
    started = core.runner.run

    def late(*given, **more):
        time.sleep(0.5)
        return started(*given, **more)

    monkeypatch.setattr(core.runner, "run", late)
    said = core.commands.run("run.start", program="asks.py")
    assert said.startswith("Not started yet") and "run.output" in said
    until = time.monotonic() + 10
    while True:
        runs = [event.run for event, _lines, _how in core.output.runs()]
        try:
            assert "> Name:" in core.commands.run("run.send", run=runs[-1] if runs else 0, wait_for="Name:")
            return
        except ValueError:  # not yet
            assert time.monotonic() < until
            time.sleep(0.05)
