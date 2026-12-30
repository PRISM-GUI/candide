"""The project's files checked by pre-commit, with a stand-in for it, and the hook turned on from the offer."""

import concurrent.futures
import os
import subprocess
import sys
import time

import pytest

from candide.core import commit_checks
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import commit_checks as plugin
from candide.plugins.run import Program
from conftest import write_program

CONFIGURATION = "repos:\n- repo: local\n  hooks:\n  - id: ruff\n    name: ruff\n    entry: ruff\n    language: system\n"
OUTPUT = """\
trim trailing whitespace.................................................Failed
- hook id: trailing-whitespace
- exit code: 1
- files were modified by this hook

Fixing a.py

check yaml...............................................................Failed
- hook id: check-yaml
- exit code: 1

while parsing a flow node
expected the node content, but found '<stream end>'
  in "b.yml", line 2, column 1

check toml...........................................(no files to check)Skipped
fix end of files.........................................................Passed
ruff.....................................................................Failed
- hook id: ruff
- exit code: 1

a.py:2:12: F821 Undefined name `y`
  |
1 | def f(x):
2 |     return y
  |            ^ F821
  |

Found 1 error.

ruff-format..............................................................Failed
- hook id: ruff-format
- files were modified by this hook

1 file reformatted

mypy.....................................................................Failed
- hook id: mypy
- exit code: 1

a.py:5: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]
Found 1 error in 1 file (checked 1 source file)
"""
SAID = "check-yaml, ruff and mypy found something, trailing-whitespace and ruff-format changed files: look at them, then commit again"
MYPY = 'error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]'
FAKE = """\
import pathlib, sys, time
argv = sys.argv[1:]
pathlib.Path(%(record)r).write_text(" ".join(argv), encoding="utf-8")
if argv and argv[0] == "install":
    hook = pathlib.Path(%(hook)r)
    hook.parent.mkdir(parents=True, exist_ok=True)
    print(%(install_said)r)
    hook.write_text("#!/bin/sh\\n")
    sys.exit(%(install_code)r)
time.sleep(%(sleep)r)
print(%(said)r)
sys.exit(%(code)r)
"""


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _repository(root, config=CONFIGURATION, trusted=True):
    """A repository at `root`, whose commits a configuration checks when `config` is not None."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    if config is not None:
        (root / commit_checks.CONFIG).write_text(config)
    (root / "a.py").write_text("def f(x):\n    return y\n")
    (root / "b.yml").write_text("a: [b\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    if trusted:
        Trust().trust(root)
    return root


def _fake(folder, record, hook, said="", code=1, install_said="", install_code=0, sleep=0):
    """A pre-commit that says what it is asked to, and writes the hook when it installs."""
    folder.mkdir(parents=True, exist_ok=True)
    source = FAKE % {
        "record": str(record),
        "hook": str(hook),
        "said": said,
        "code": code,
        "install_said": install_said,
        "install_code": install_code,
        "sleep": sleep,
    }
    return str(write_program(folder, "pre-commit", source))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A trusted repository whose commits are checked, and a stand-in for pre-commit that finds what the hooks above found."""
    root = _repository(tmp_path / "work")
    record, hook = tmp_path / "asked.txt", root / ".git" / "hooks" / "pre-commit"
    monkeypatch.setattr(plugin, "project_program", lambda _root: _fake(tmp_path / "bin", record, hook, said=OUTPUT))
    return root, record, hook


def _opened(root):
    """The project's core, its plugin there: an install older than this plugin's entry point has none."""
    core = open_workspace(root)
    if core.commit_checks is None:
        plugin.activate(core)
    return core


def _facts(core):
    return sorted(
        (fact.location.path, fact.location.range.start.line, fact.location.range.start.character, fact.message)
        for fact in core.facts.all("diagnostic")
        if fact.source == plugin.SOURCE
    )


def _until(wanted, seconds=20.0):
    """`wanted`'s first true answer: it is asked once more only while it said no (cancel_running cancels when it says yes)."""
    until = time.monotonic() + seconds
    while not (answer := wanted()) and time.monotonic() < until:
        time.sleep(0.02)
    return answer


def test_the_checks_are_offered_where_no_hook_is_there(project):
    root, _record, hook = project
    core = _opened(root)
    try:
        assert core.commit_checks.is_wanted is True
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/bin/sh\nnpm test\n")  # somebody else's: it stays
        assert core.commit_checks.is_wanted is False
        hook.write_text("#!/bin/sh\n# File generated by pre-commit: https://pre-commit.com\nexec pre-commit hook-impl\n")
        assert core.commit_checks.is_wanted is False
        hook.unlink()
        assert core.commit_checks.is_wanted is True
    finally:
        core.close()


def test_a_repository_whose_top_is_above_the_project_is_not_offered(tmp_path, monkeypatch):
    root = _repository(tmp_path / "repo")
    monkeypatch.setattr(plugin, "project_program", lambda _root: _fake(tmp_path / "bin", tmp_path / "asked.txt", root / "hook"))
    (root / "sub").mkdir()
    (root / "sub" / commit_checks.CONFIG).write_text(CONFIGURATION)
    core = _opened(root / "sub")
    try:
        assert core.commit_checks.is_wanted is False
    finally:
        core.close()


def test_nothing_is_offered_where_nothing_checks_the_commits(tmp_path, monkeypatch):
    root = _repository(tmp_path / "work", config=None)
    monkeypatch.setattr(plugin, "project_program", lambda _root: _fake(tmp_path / "bin", tmp_path / "asked.txt", root / "hook"))
    core = _opened(root)
    try:
        assert core.commit_checks.is_wanted is False
    finally:
        core.close()


def test_a_run_puts_what_it_finds_at_its_place(project):
    root, record, _hook = project
    core = _opened(root)
    try:
        assert core.commands.run("commit_checks.run") == SAID
        assert record.read_text() == "run --color never --all-files"
        assert _facts(core) == [
            ("a.py", 1, 11, "F821 Undefined name `y`"),
            ("a.py", 4, 0, MYPY),
            ("b.yml", 1, 0, "expected the node content, but found '<stream end>'"),
        ]
    finally:
        core.close()


def test_a_commit_that_a_hook_refused_leaves_its_problems_until_one_works(project):
    root, _record, _hook = project
    core = _opened(root)
    try:
        assert core.commit_checks.told(OUTPUT) == SAID
        assert len(_facts(core)) == 3
        core.commit_checks.cleared()
        assert _facts(core) == []
    finally:
        core.close()


def test_only_the_files_of_the_project_are_asked(project, tmp_path_factory):
    root, record, _hook = project
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "c.py"
    elsewhere.write_text("z = 1\n")
    core = _opened(root)
    try:
        assert core.commands.run("commit_checks.run", files=["nope.py", str(elsewhere), "../c.py"]) == "No file to check"
        assert core.commands.run("commit_checks.run", files=["a.py", "nope.py", str(elsewhere)]) == SAID
        assert record.read_text() == "run --color never --files a.py"
    finally:
        core.close()


def test_more_than_two_hundred_files_are_read_as_all_of_them(project):
    root, record, _hook = project
    asked = []
    for number in range(201):
        (root / f"f{number}.py").write_text("x = 1\n")
        asked.append(f"f{number}.py")
    core = _opened(root)
    try:
        assert core.commands.run("commit_checks.run", files=asked) == SAID
        assert record.read_text() == "run --color never --all-files"
    finally:
        core.close()


def test_a_folder_nobody_trusts_runs_nothing(project):
    root, record, _hook = project
    Trust().distrust(root)
    core = _opened(root)
    try:
        assert core.commit_checks.is_wanted is False
        assert "trust the folder first" in core.commands.run("commit_checks.run")
        assert not record.exists()
    finally:
        core.close()


def test_a_run_that_is_stopped_says_so(project, monkeypatch):
    root, record, hook = project
    monkeypatch.setattr(plugin, "project_program", lambda _root: _fake(root.parent / "bin", record, hook, said=OUTPUT, sleep=30))
    core = _opened(root)
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as worker:
            asked = worker.submit(core.commands.run, "commit_checks.run")
            assert _until(record.exists)
            assert _until(core.programs.cancel_running)
            assert asked.result(30) == "Stopped"
    finally:
        core.close()


def test_turning_the_hook_on_says_so(project):
    root, record, hook = project
    core = _opened(root)
    try:
        assert core.commands.run("commit_checks.turn_on") == "Each commit is checked from now on"
        assert record.read_text() == "install"
        assert hook.is_file()
        assert core.commit_checks.is_wanted is False
    finally:
        core.close()


def test_a_hook_that_could_not_be_written_says_why(project, monkeypatch):
    root, record, hook = project
    fake = _fake(root.parent / "bin", record, hook, install_said="[ERROR] Cowardly refusing", install_code=1)
    monkeypatch.setattr(plugin, "project_program", lambda _root: fake)
    core = _opened(root)
    try:
        assert core.commands.run("commit_checks.turn_on") == "Cowardly refusing"
    finally:
        core.close()


def test_nothing_is_offered_where_the_user_keeps_the_hooks_elsewhere(project):
    root, _record, _hook = project
    _git(root, "config", "core.hooksPath", ".githooks")  # pre-commit refuses to write there
    core = _opened(root)
    try:
        assert core.commit_checks.is_wanted is False
    finally:
        core.close()


def test_a_folder_nobody_trusts_gets_no_hook(project):
    root, record, hook = project
    Trust().distrust(root)
    core = _opened(root)
    try:
        assert "trust the folder first" in core.commands.run("commit_checks.turn_on")
        assert not record.exists() and not hook.exists()
    finally:
        core.close()


def test_the_user_program_goes_on_while_the_files_are_checked(project):
    root, _record, _hook = project
    core = _opened(root)
    try:
        with concurrent.futures.ThreadPoolExecutor(1) as worker:
            program = worker.submit(core.programs.run, Program([sys.executable, "-c", "import time; time.sleep(60)"], root, {}))
            assert _until(lambda: core.output.running_on("run"))
            assert core.commands.run("commit_checks.run") == SAID
            assert not program.done()
            core.commands.run("run.stop")
            assert program.result(20).cancelled
    finally:
        core.close()


def test_what_was_found_in_a_file_goes_once_it_is_saved(project):
    root, _record, _hook = project
    core = _opened(root)
    try:
        core.commands.run("commit_checks.run")
        core.workspace._tell([(str(root / "a.py"), "modified")])  # what a hook itself changed, told late
        assert [path for path, *_ in _facts(core)] == ["a.py", "a.py", "b.yml"]
        os.utime(root / "a.py", ns=(1, 1))
        core.workspace._tell([(str(root / "a.py"), "modified")])
        assert _until(lambda: [path for path, *_ in _facts(core)] == ["b.yml"])
    finally:
        core.close()


def test_a_file_is_named_from_the_top_of_the_repository_or_whole(tmp_path):
    top = _repository(tmp_path / "repo")
    root = top / "sub"
    root.mkdir()
    (root / "c.py").write_text("x\n" * 9)
    core = _opened(root)
    try:
        core.commit_checks.told(f"lint\nsub/c.py:3: here\n{root}/c.py:4: whole\na.py:1: above\n{top}/a.py:1: above too\nno.py:5: not there")
        assert _facts(core) == [("c.py", 2, 0, "here"), ("c.py", 3, 0, "whole")]
    finally:
        core.close()
