"""The programs of this very test, as the system tells them."""

import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import psutil
import pytest

from candide.core.core import open_workspace
from candide.plugins.monitor import _disk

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


def test_the_peaks_join_the_facts_now_and_then_and_when_the_project_closes(tmp_path, child, monkeypatch):
    monkeypatch.setattr("candide.core.usage.WORTH_KEEPING", 0.05)
    monkeypatch.setattr("candide.plugins.monitor.KEPT_EVERY", 0.3)
    core = open_workspace(tmp_path)
    core.monitor._interval = 0.05
    recorded = []
    core.facts.observe_runs(lambda _run: recorded.extend(core.facts.query("select * from usage_history")))
    _read_until(core.monitor, lambda: recorded)  # by its own thread
    monkeypatch.setattr("candide.plugins.monitor.KEPT_EVERY", 1e6)
    core.monitor.keep_peaks()
    recorded.clear()
    since = time.time()
    _read_until(core.monitor, lambda: (p := _named(core.monitor, "hungry")) is not None and p.samples[-1][0] > since + 0.5)
    core.close()
    kept = {row["name"]: row for row in recorded}
    assert kept["hungry"]["memory_mb"] > 0 and kept["All together"]["memory_mb"] > kept["hungry"]["memory_mb"]


def test_the_disk_is_read_where_the_system_tells():
    assert _disk(SimpleNamespace(io_counters=lambda: SimpleNamespace(read_bytes=3, write_bytes=4))) == 7
    assert _disk(SimpleNamespace()) == 0  # macOS


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="only some systems tell")
def test_the_disk_of_a_real_process():
    assert isinstance(_disk(psutil.Process()), int)


def test_a_worktrees_core_answers_with_the_monitor_of_its_project(tmp_path):
    (tmp_path / "own").mkdir()
    (tmp_path / "tree").mkdir()
    own = open_workspace(tmp_path / "own")
    try:
        watching = [thread.name for thread in threading.enumerate()].count("candide-monitor")
        tree = open_workspace(tmp_path / "tree", host=own)
        try:
            assert tree.monitor is own.monitor
            assert [thread.name for thread in threading.enumerate()].count("candide-monitor") == watching
            own.monitor.read()
            assert tree.commands.run("monitor.programs") == own.commands.run("monitor.programs") != []
        finally:
            tree.close()
        assert not own.monitor._stopped.is_set()
    finally:
        own.close()


def test_what_a_killed_candide_used_is_kept(tmp_path, child, monkeypatch):
    monkeypatch.setattr("candide.core.usage.WORTH_KEEPING", 0.05)
    monkeypatch.setattr("candide.plugins.monitor.ASIDE_EVERY", 0.1)
    core = open_workspace(tmp_path)
    core.monitor._interval = 0.05
    aside = tmp_path / ".candide" / "peaks.json"
    _read_until(core.monitor, lambda: aside.exists() and "hungry" in aside.read_text())
    left = aside.read_text()
    core.close()
    assert not aside.exists()  # they are in the facts

    aside.write_text(left)
    began = time.time()
    core = open_workspace(tmp_path)
    try:
        runs = "select distinct run from usage_history where name = 'hungry'"
        end = time.monotonic() + 20
        while len(core.facts.query(runs)) < 2:
            assert time.monotonic() < end
            time.sleep(0.05)
        (last,) = core.facts.query("select max(taken) as at from runs where source = 'monitor'")
        assert last["at"].timestamp() <= began + 1
    finally:
        core.close()


@pytest.mark.parametrize("text", ["{", "[]", '{"a": {"first": "x"}}', '{"a": {"first": 0, "last": 1e300}}'])
def test_a_file_of_peaks_that_makes_no_sense_is_dropped(tmp_path, text):
    (tmp_path / ".candide").mkdir()
    (tmp_path / ".candide" / "peaks.json").write_text(text)
    core = open_workspace(tmp_path)
    try:
        core.monitor.stop()
        assert core.facts.query("select * from usage_history") == []
        assert not (tmp_path / ".candide" / "peaks.json").exists()
    finally:
        core.close()
