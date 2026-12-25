"""Who wrote a line, on real repositories."""

import os
import subprocess
import time

import pytest

from candide.plugins.git import Git
from candide.plugins.git_blame import Blamed, GitBlame, blame_lines, parse_blame
from git_help import git, made


def _commit(root, who, when, message, text):
    (root / "a.txt").write_text(text, newline="")
    git(root, "add", "-A")
    env = {**os.environ, "GIT_AUTHOR_NAME": who, "GIT_AUTHOR_DATE": f"{when} +0000"}
    subprocess.run(["git", "commit", "-m", message], cwd=root, check=True, capture_output=True, env=env)
    return git(root, "rev-parse", "HEAD").strip()


@pytest.fixture
def repo(tmp_path):
    made(tmp_path, b_txt="b\n")
    return tmp_path


@pytest.fixture
def two(repo):
    ada = _commit(repo, "Ada", 1_000_000_000, "the router\n\nits body", "one\ntwo\nthree\n")
    bob = _commit(repo, "Bob", 1_100_000_000, "fix it", "one\n2\nthree\n")
    return repo, ada, bob


@pytest.fixture
def blame(two):
    blame = GitBlame(Git(two[0]))
    yield blame
    blame.stop()


def _line(blame, text, line, commit="x"):
    return blame.line("a.txt", text, line, commit).result(20)


def test_each_line_has_its_commit(two, blame):
    _repo, ada, bob = two
    text = "one\n2\nthree\n"
    assert _line(blame, text, 1) == Blamed(1, ada, "Ada", 1_000_000_000, "the router")
    assert _line(blame, text, 2) == Blamed(2, bob, "Bob", 1_100_000_000, "fix it")


def test_the_whole_file_at_once(two, blame):
    _repo, ada, bob = two
    lines = blame.whole("a.txt", "one\n2\nmine\nthree\n").result(20)
    assert [(line.line, line.sha) for line in lines] == [(1, ada), (2, bob), (3, ""), (4, ada)]
    assert blame.whole("no.txt", "x").result(20) is None


def test_a_line_that_is_not_saved_is_yours_and_the_others_keep_theirs(two, blame):
    _repo, ada, _bob = two
    text = "mine\none\n2\nthree\n"
    assert _line(blame, text, 1) == Blamed(1, "", "", 0, "")
    assert _line(blame, text, 2) == Blamed(2, ada, "Ada", 1_000_000_000, "the router")
    assert _line(blame, text, 5) is None  # after the last newline


def test_a_file_with_the_line_ends_of_windows(repo):
    sha = _commit(repo, "Ada", 1_000_000_000, "from Windows", "one\r\ntwo\r\n")
    blame = GitBlame(Git(repo))
    assert _line(blame, "one\ntwo\n", 2).sha == sha
    blame.stop()


def test_what_git_does_not_have(two, blame):
    repo, *_ = two
    (repo / "new.txt").write_text("x\n")
    assert blame.line("new.txt", "x\n", 1, "x").result(20) is None


def test_an_answer_is_kept_until_the_text_or_the_commit_is_another(two, blame, monkeypatch):
    started = []
    start = blame._git.start
    monkeypatch.setattr(blame._git, "start", lambda argv: started.append(argv) or start(argv))
    for text, commit in (("one\n", "x"), ("one\n", "x"), ("one\n", "y"), ("two\n", "y")):
        _line(blame, text, 1, commit)
    assert len(started) == 3


def test_a_new_question_ends_the_one_before(two, blame, monkeypatch):
    """Git may work for long on an old file: the caret has moved on."""
    start = blame._git.start
    slow = lambda argv: subprocess.Popen(["sleep", "30"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    monkeypatch.setattr(blame._git, "start", slow)
    first = blame.line("a.txt", "one\n", 1, "x")
    while blame._running is None:
        time.sleep(0.01)
    monkeypatch.setattr(blame._git, "start", start)
    began = time.monotonic()
    assert _line(blame, "one\n2\nthree\n", 2).author == "Bob"
    assert first.result(1) is None and time.monotonic() - began < 15


def test_no_program_of_the_repository_runs(two, blame):
    repo, *_ = two
    ran, program = repo / ".git" / "ran", repo / ".git" / "program"
    program.write_text(f"#!/bin/sh\ntouch {ran}\ncat \"$1\"\n")
    program.chmod(0o755)
    (repo / ".gitattributes").write_text("*.txt diff=odd\n")
    for name in ("diff.odd.textconv", "diff.external", "core.fsmonitor", "gpg.program"):
        git(repo, "config", name, str(program))
    assert _line(blame, "one\n2\nthree\n", 2, "z").author == "Bob"
    assert blame_lines(Git(repo), "a.txt", 1, 1)[0]["author"] == "Ada"
    assert not ran.exists()


def test_the_lines_an_agent_asks_for(two):
    repo, ada, _bob = two
    lines = blame_lines(Git(repo), "a.txt", 1, 99)
    assert [(line["line"], line["author"]) for line in lines] == [(1, "Ada"), (2, "Bob"), (3, "Ada")]
    assert lines[0] == {"line": 1, "sha": ada, "author": "Ada", "time": 1_000_000_000, "subject": "the router"}
    for path, first in (("../x", 1), ("a.txt", 9), ("a.txt", 0)):
        with pytest.raises(ValueError):
            blame_lines(Git(repo), path, first, 99)


def test_a_message_like_a_header():
    raw = f"{'a' * 40} 1 1 1\nauthor A\nauthor-time 5\nsummary {'b' * 40} 9 9\nfilename x\n\tauthor Eve\n"
    assert parse_blame(raw) == [Blamed(1, "a" * 40, "A", 5, f"{'b' * 40} 9 9")]
