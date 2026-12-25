"""The programs that run now, for the debugger to join one."""

import os
import subprocess
import sys

import pytest

from candide.core import processes


@pytest.fixture
def program(tmp_path):
    started = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "a word"], cwd=tmp_path)
    yield started
    started.kill()
    started.wait()


def test_the_projects_programs_come_first_and_candide_is_not_among_them(program, tmp_path):
    listed = processes.running(tmp_path)
    assert listed[0].pid == program.pid and listed[0].near and listed[0].is_python
    assert listed[0].text.endswith("'a word'")
    assert not {os.getpid(), os.getppid()} & {each.pid for each in listed}
    assert processes.find(program.pid, tmp_path) == listed[0] and processes.find(os.getpid(), tmp_path) is None
    assert processes.is_started_here(program.pid) and not processes.is_started_here(os.getppid())


@pytest.mark.parametrize("name, python", [("/usr/bin/python3.14", True), ("python.exe", True), ("python3.14t", True), ("pythonista", False), ("ninja", False)])
def test_which_programs_are_python(name, python):
    assert processes.Running(1, [name], 0.0).is_python is python


@pytest.mark.parametrize(
    "command, name",
    [
        (["/usr/bin/python3", "-u", "/home/me/serve.py", "--key", "secret"], "serve.py"),
        (["python3", "-m", "http.server", "8000"], "http.server"),
        (["python3", "-c", "secret()"], "python3"),
        (["python3"], "python3"),
        (["./sensor", "--key", "secret"], "sensor"),
    ],
)
def test_a_name_says_nothing_of_what_a_program_was_given(command, name):
    assert processes.Running(1, command, 0.0).name == name


@pytest.mark.parametrize("scope, said", [("0\n", ""), ("1\n", "sudo sysctl"), ("3\n", "runs already.")])
def test_a_system_that_forbids_it_says_so(monkeypatch, tmp_path, scope, said):
    (tmp_path / "scope").write_text(scope)
    monkeypatch.setattr(processes, "_SCOPE", tmp_path / "scope")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "geteuid", lambda: 1000, raising=False)
    why = processes.refusal()
    assert (said in why and why.endswith(".") and len(why) < 140) if said else why == ""
