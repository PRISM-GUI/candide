"""A commit that the project's own hook refuses: all it said in the Run panel, what it found in the Problems, and the message
still in its box."""

import contextlib
import os

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins import commit_checks as plugin
from git_help import git, made, write

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the hook is a shell script")

OUTPUT = """\
trim trailing whitespace.................................................Failed
- hook id: trailing-whitespace
- exit code: 1
- files were modified by this hook

Fixing a.py

ruff.....................................................................Failed
- hook id: ruff
- exit code: 1

a.py:2:12: F821 Undefined name `y`

mypy.....................................................................Failed
- hook id: mypy
- exit code: 1

a.py:5: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]
Found 1 error in 1 file (checked 1 source file)
"""
SAID = "ruff and mypy found something, trailing-whitespace changed files: look at them, then commit again"


@pytest.fixture
def repo(tmp_path):
    return made(tmp_path / "work", a_py="def f(x):\n    return x\n", b_yml="a: [b\n")


@contextlib.contextmanager
def _shown(root, seconds=20):
    """The window on `root`, its plugin there: an install older than this plugin's entry point has none."""
    core = open_workspace(root)
    if core.commit_checks is None:
        plugin.activate(core)
    window = build_window(core)
    try:
        with prism.headless(window, timeout=seconds) as app:
            app.wait_until(lambda: window.git_branch.value, 10)
            yield window, app
    finally:
        window.close()


def _hook(root, said: str, code: int) -> None:
    """What git runs before a commit, saying `said` and ending with `code`."""
    hooks = root / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    hook = hooks / "pre-commit"
    hook.write_text(f"#!/bin/sh\ncat <<'END'\n{said}END\nexit {code}\n")
    hook.chmod(0o755)


def _problems(window):
    return sorted(
        (fact.location.path, fact.location.range.start.line, fact.message)
        for fact in window.core.facts.all("diagnostic")
        if fact.source == plugin.SOURCE
    )


def _commit_asked(window, app, message: str) -> None:
    window.git_message.value = message
    window.git_commit.value += 1
    app.wait_until(lambda: window.status.value != "git…", 20)


def test_a_commit_that_a_hook_refuses_says_all_of_it(repo):
    write(repo, a_py="def f(x):\n    return y\n")
    _hook(repo, OUTPUT, 1)
    with _shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit all (1)", 20)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: window.status.value.startswith("Not committed: "), 20)
        assert window.status.value == "Not committed: " + SAID
        assert window.git_message.value == "second"
        assert "$ git commit" in window.run_lines.text and "F821 Undefined name `y`" in window.run_lines.text
        assert "Not committed" in window.run_lines.text
        assert _problems(window) == [
            ("a.py", 1, "F821 Undefined name `y`"),
            ("a.py", 4, 'error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]'),
        ]
        app.wait_until(lambda: "problems" in (*window.layout.shown, window.layout.auto_open), 20)
    assert git(repo, "log", "--format=%s").strip() == "first"


def test_a_commit_that_works_takes_the_problems_away(repo):
    write(repo, a_py="def f(x):\n    return y\n")
    _hook(repo, OUTPUT, 1)
    with _shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit all (1)", 20)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: window.status.value.startswith("Not committed: "), 20)
        assert _problems(window)
        _hook(repo, "all is well\n", 0)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: _problems(window) == [], 20)
    assert git(repo, "log", "-1", "--format=%s").strip() == "second"


def test_all_that_another_hook_says_is_shown_and_its_places_too(repo):
    write(repo, a_py="def f(x):\n    return y\n")
    _hook(repo, "running the tests\na.py:2: y is not there\n3 tests failed\n", 1)
    with _shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit all (1)", 20)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: window.status.value == "Not committed: 3 tests failed", 20)
        assert "running the tests" in window.run_lines.text
        assert _problems(window) == [("a.py", 1, "y is not there")]


def test_a_refused_amend_says_all_of_it(repo):
    write(repo, a_py="def f(x):\n    return y\n")
    git(repo, "add", "-A")
    with _shown(repo) as (window, app):
        _hook(repo, "first line\nlast line\n", 1)
        app.wait_until(lambda: window.git_commit.text.startswith("Commit"), 20)
        window._post(lambda: window._git.box.choose("Amend the last commit"))
        app.wait_until(lambda: window.git_message.value == "first", 20)
        _commit_asked(window, app, "first, again")
        app.wait_until(lambda: window.status.value == "Not committed: last line", 20)
        assert "first line" in window.run_lines.text and window.git_message.value == "first, again"


@pytest.mark.parametrize("first", (True, False))
def test_what_was_put_right_after_a_refusal_is_what_the_next_commit_takes(repo, tmp_path, first):
    """"Commit all" had staged the files as they were."""
    if first:
        write(repo, a_py="def f(x):\n    return y\n")
    else:
        repo = tmp_path / "new"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        git(repo, "config", "user.name", "Test")
        git(repo, "config", "user.email", "test@example.com")
        write(repo, a_py="def f(x):\n    return y\n")
        Trust().trust(repo)
    _hook(repo, "first line\nlast line\n", 1)
    with _shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit all (1)", 20)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: window.status.value == "Not committed: last line", 20)
        assert git(repo, "status", "--porcelain").strip() == ("M a.py" if first else "?? a.py")
        write(repo, a_py="def f(x):\n    return x + 1\n")
        _hook(repo, "all is well\n", 0)
        _commit_asked(window, app, "second")
        app.wait_until(lambda: window.git_message.value == "", 20)
    assert git(repo, "show", "HEAD:a.py") == "def f(x):\n    return x + 1\n"
