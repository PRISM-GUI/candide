"""What the Herdr panel says of machines and terminals."""

import os
import shlex
import shutil
import subprocess

import pytest

from candide.core.herdr import Machine, Snapshot, Terminal
from candide.ui.herdr_window import AGENTS, SHELL, HerdrTree, command_of, news


def _snapshot(status="", message=""):
    return Snapshot(
        (Machine("box", "connected"), Machine("far", "needs_login", "ssh wants a password")),
        (Terminal("t1", "shell", "/home/me/lib"), Terminal("box/t1", "claude", "/srv/app", status, message)),
    )


def test_terminals_are_under_their_machine():
    tree = HerdrTree()
    tree.show(_snapshot("blocked", "may I run it?"))
    roots = [tree.root_at(i) for i in range(tree.root_count())]
    assert [tree.label(root) for root in roots] == ["This computer", "box", "far"]
    assert [tree.child_count(root) for root in roots] == [1, 1, 0]
    assert tree.note(roots[2]) == "needs login ssh wants a password" and tree.tone(roots[2]) == "warning"
    claude = tree.child_at(roots[1], 0)
    assert tree.label(claude) == "claude" and tree.note(claude) == "may I run it?  app" and tree.tone(claude) == "warning"


def test_a_row_keeps_its_id_and_a_gone_one_is_nothing():
    tree = HerdrTree()
    tree.show(_snapshot())
    claude = tree.child_at(tree.root_at(1), 0)
    tree.show(_snapshot("working"))
    assert tree.child_at(tree.root_at(1), 0) == claude and tree.note(claude) == "working  app"
    tree.show(Snapshot())
    assert tree.at(claude) is None and tree.label(claude) == "" and tree.root_count() == 1


def test_only_a_change_that_matters_is_told():
    assert news(None, _snapshot("blocked")) == ""  # what was so when Candide started
    assert news(_snapshot("working"), _snapshot("blocked", "ok?")) == "claude on box needs you: ok?"
    assert news(_snapshot("working"), _snapshot("done")) == "claude on box is done"
    assert news(_snapshot("done"), _snapshot("working")) == ""
    assert news(_snapshot("blocked"), _snapshot("blocked")) == ""


def test_a_task_is_one_word_of_the_command():
    task = "it's `rm -rf` $HOME; \"quoted\"\nsecond line"
    for title, (program, *_rest) in AGENTS.items():
        argv = command_of(title, task)
        assert argv[:2] == ["sh", "-c"] and shlex.split(argv[-1])[-1] == task and program in argv[-1]
    assert command_of(SHELL, "") == []  # the machine's own shell
    assert command_of("reviewer", "look at x") == ["reviewer", "look at x"]


@pytest.mark.skipif(os.name == "nt", reason="Herdr runs these in a Unix shell")
@pytest.mark.parametrize("shell", ["sh", "bash", "zsh", "tcsh", "fish"])
def test_a_task_reaches_the_program_as_it_was_typed(shell, monkeypatch):
    """fish reads a backslash before a quote its own way: it must not be the one that reads the task."""
    if shutil.which(shell) is None:
        pytest.skip(f"no {shell}")
    task = "it's `echo no` $HOME; \"quoted\"\nsecond line \\'\"; echo injected #"
    monkeypatch.setenv("SHELL", shutil.which(shell))
    argv = command_of("Fake", task, {"Fake": ["printf", "%s"]})
    assert subprocess.run(argv, capture_output=True, text=True, check=True).stdout == task


@pytest.mark.skipif(os.name == "nt", reason="Herdr runs these in a Unix shell")
def test_the_login_shell_never_reads_the_task(tmp_path, monkeypatch):
    shell = tmp_path / "shell"
    shell.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    shell.chmod(0o755)
    monkeypatch.setenv("SHELL", str(shell))
    said = [subprocess.run(command_of("Claude Code", task), capture_output=True, text=True).stdout for task in ("a", "\\'; b")]
    assert said[0] == said[1] == '-l\n-c\nexec sh -c "$CANDIDE_RUN"\n'
