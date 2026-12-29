import os
import sys
import time

import pytest
from conftest import process_alive as _pid_alive

from candide.core.runner import LocalRunner


def test_lines_arrive_in_order_stdout_and_stderr_merged(tmp_path):
    lines = []
    script = (
        "import sys; print('a', flush=True); sys.stderr.write('b\\n'); sys.stderr.flush(); "
        "print('c', end='')"
    )
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lines.append)
    assert handle.wait(10) == 0
    assert lines == ["a", "b", "c"]  # the last line, with no newline, too


def test_a_bad_byte_is_replaced(tmp_path):
    lines = []
    script = "import sys; sys.stdout.buffer.write(b'x\\xff\\n')"
    LocalRunner().run([sys.executable, "-c", script], tmp_path, lines.append).wait(10)
    assert lines == ["x�"]


def test_the_exit_code_is_returned(tmp_path):
    handle = LocalRunner().run(
        [sys.executable, "-c", "raise SystemExit(3)"], tmp_path, lambda _: None
    )
    assert handle.wait(10) == 3


@pytest.mark.timeout(20)
def test_cancel_stops_the_command_and_its_children(tmp_path):
    marker = tmp_path / "child-alive"
    child = f"import time, pathlib; time.sleep(1.5); pathlib.Path({str(marker)!r}).write_text('x')"
    script = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)"
    )
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lambda _: None)
    time.sleep(0.5)
    handle.cancel()
    assert handle.wait(10) == -1
    assert handle.cancelled
    time.sleep(2)
    assert not marker.exists()


def test_read_text_of_a_missing_file_is_none(tmp_path):
    assert LocalRunner().read_text(tmp_path / "nope.json") is None


def test_read_text_reads_a_file(tmp_path):
    (tmp_path / "a.json").write_text("[1]", encoding="utf-8")
    assert LocalRunner().read_text(tmp_path / "a.json") == "[1]"
    (tmp_path / "b.txt").write_bytes(b"A=1\r\nB=2\r\n")
    assert LocalRunner().read_text(tmp_path / "b.txt") == "A=1\nB=2\n"


@pytest.mark.timeout(20)
def test_run_cancel_kills_a_process_that_ignores_terminate_after_the_grace(tmp_path):
    import threading

    started = threading.Event()
    script = (
        "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        "print('ready', flush=True); time.sleep(30)"
    )
    handle = LocalRunner().run(
        [sys.executable, "-c", script], tmp_path, lambda _line: started.set()
    )
    assert started.wait(10)
    begun = time.monotonic()
    handle.cancel(0.5)  # the grace: the default 3 s would take longer than the bound below
    assert handle.wait(10) == -1
    assert time.monotonic() - begun < 2.5


def _leaves_a_child(tmp_path, child_code):
    """A program that starts a child (in its own pid file) and exits at once; returns the pid."""
    pidfile = tmp_path / "child.pid"
    script = (
        "import subprocess, sys; "
        f"p = subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))"
    )
    return script, pidfile


@pytest.mark.timeout(30)
def test_cancel_after_the_main_process_exited_still_ends_its_children(tmp_path):
    script, pidfile = _leaves_a_child(tmp_path, "import time; time.sleep(60)")
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lambda _: None)
    handle._process.wait()
    while not pidfile.exists() or not pidfile.read_text():
        time.sleep(0.05)
    pid = int(pidfile.read_text())
    handle.cancel(grace=1.0)
    handle.wait(10)
    time.sleep(0.3)
    assert not _pid_alive(pid)


@pytest.mark.timeout(30)
def test_wait_does_not_hang_on_a_child_that_holds_the_pipe(tmp_path):
    script, pidfile = _leaves_a_child(tmp_path, "import time; time.sleep(60)")
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lambda _: None)
    assert handle.wait() == 0
    time.sleep(0.3)
    assert not _pid_alive(int(pidfile.read_text()))


@pytest.mark.timeout(30)
def test_a_wait_with_a_timeout_ends_a_child_that_holds_the_pipe(tmp_path):
    script, pidfile = _leaves_a_child(tmp_path, "import time; time.sleep(60)")
    handle = LocalRunner().run([sys.executable, "-c", script], tmp_path, lambda _: None)
    while not pidfile.exists() or not pidfile.read_text():
        time.sleep(0.05)
    pid = int(pidfile.read_text())
    assert handle.wait(1) == 0
    time.sleep(0.3)
    assert not _pid_alive(pid)


def test_the_environment_is_added_to_the_inherited_one(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_KEPT", "kept")
    lines = []
    script = "import os; print(os.environ['CANDIDE_KEPT'], os.environ['CANDIDE_ADDED'])"
    LocalRunner().run(
        [sys.executable, "-c", script], tmp_path, lines.append, {"CANDIDE_ADDED": "added"}
    ).wait(10)
    assert lines == ["kept added"]
