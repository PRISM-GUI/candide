"""The programs of this very test, as the system tells them."""

import subprocess
import sys
import time

import pytest

from candide.core.core import open_workspace

_CHILD = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)"


@pytest.fixture
def monitor(tmp_path):
    core = open_workspace(tmp_path)
    core.monitor.stop()  # read when the test says so
    yield core.monitor
    core.close()


@pytest.fixture
def child(tmp_path):
    script = tmp_path / "hungry.py"
    script.write_text(_CHILD)
    process = subprocess.Popen([sys.executable, str(script)])
    yield process
    process.kill()
    process.wait()


def _named(monitor, name):
    return next((p for p in monitor.programs() if p.name == name), None)


def _read_until(monitor, true):
    end = time.monotonic() + 20
    while not true():
        assert time.monotonic() < end
        time.sleep(0.05)
        monitor.read()


def test_a_program_and_its_child_are_one_line_and_stop_together(monitor, child):
    _read_until(monitor, lambda: (p := _named(monitor, "hungry")) is not None and p.processes == 2)
    program = _named(monitor, "hungry")
    assert program.pid == child.pid and program.memory > 1_000_000
    assert _named(monitor, "Candide") is not None
    monitor.end(program.pid)
    child.wait(5)
    monitor.read()
    assert all(p.pid != child.pid for p in monitor.programs() if p.ended is None)


def test_only_a_program_of_the_project_is_stopped(monitor, child):
    monitor.read()
    for pid in (1, monitor.programs()[0].pid if _named(monitor, "Candide") is monitor.programs()[0] else 1):
        with pytest.raises(ValueError):
            monitor.end(pid)


def test_the_tools_say_what_is_used_and_since_when(monitor, child):
    for _ in range(5):
        monitor.read()
    said = monitor.programs_command()
    assert said["machine"]["memory_mb"] > said["machine"]["available_mb"] > 0
    assert "hungry" in [program["name"] for program in said["programs"]]
    history = monitor.history_command(child.pid, points=2)
    assert len(history) == 2 and history[-1]["seconds_ago"] == 0 and history[-1]["memory_mb"] > 0
    assert monitor.history_command(999_999_999) == []
    assert monitor.history_command()[-1]["memory_mb"] >= history[-1]["memory_mb"]


def test_an_observer_hears_of_a_program_over_the_limit(monitor, child, monkeypatch):
    heard = []
    monitor.observe(heard.extend)
    monitor._core.settings.current = monitor._core.settings.current.model_copy(update={"memory_alert_percent": 0})
    for _ in range(4):
        monitor.read()
    assert len([alert for alert in heard if alert.pid == child.pid]) == 1
