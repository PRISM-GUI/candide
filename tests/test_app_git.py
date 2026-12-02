"""The window's git side: branch in the status bar, tree letters, the Changes panel, diff tabs and
the changed-line bars, on real repositories made in tmp_path."""

import os
import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust


def _git(root, *args):
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


@pytest.fixture
def repo(tmp_path):
    """A repository with a.py committed then changed on disk, and an untracked new.py."""
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    (tmp_path / "a.py").write_text("x = 1\ny = 2\n")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-m", "first")
    (tmp_path / "a.py").write_text("x = 1\ny = 3\n")
    (tmp_path / "new.py").write_text("z = 0\n")
    return tmp_path


@pytest.fixture
def trusted(repo):
    Trust().trust(repo)
    return repo


def _labels(window):
    source = window.git_rows_source
    return [source.label(index) for index in range(source.root_count())]


def _tree_label(window, path):
    source = window.tree_source
    return source.label(source.id_of(path))


def test_the_window_shows_the_branch_the_letters_and_the_changes(trusted):
    window = build_window(open_workspace(trusted))
    try:
        assert "changes" in [name for name, _title, _build in window.core.panels.entries()]
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value == "main", 5)
            assert _tree_label(window, "a.py") == "a.py  M"
            assert _tree_label(window, "new.py") == "new.py  ?"
            assert _labels(window) == ["Changes (2)", "  M a.py", "  ? new.py"]
    finally:
        window.close()


def test_no_repository_no_changes_panel(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    try:
        assert "changes" not in [name for name, _title, _build in window.core.panels.entries()]
    finally:
        window.close()


def test_a_change_row_opens_its_diff_in_a_tab(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.activate(_labels(window).index("  M a.py"))
            app.wait_until(lambda: "diff:a.py" in window.open_files.to_list(), 5)
            diff = window._git.diffs["diff:a.py"]
            assert diff.language == "diff"
            assert "-y = 2\n+y = 3" in diff.text
            window.open_files.erase(window.open_files.to_list().index("diff:a.py"))
            app.wait_until(lambda: window._git.diffs == {}, 5)
    finally:
        window.close()


def test_stage_then_commit_empties_the_changes(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            window.git_stage.value += 1
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_message.value = "change y"
            window.git_commit.value += 1
            app.wait_until(lambda: _labels(window) == ["Changes (1)", "  ? new.py"], 5)
            assert window.git_message.value == ""
    finally:
        window.close()


def test_commit_without_a_message_says_so(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value == "main", 5)
            window.git_commit.value += 1
            app.wait_until(lambda: "commit message" in window.status.value, 5)
    finally:
        window.close()


def test_an_open_file_shows_its_changed_lines_and_follows_edits(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            app.wait_until(lambda: document.line_changes == [(1, 1, "modified")], 5)
            document.set_text("x = 1\ny = 2\nw = 4\n")  # y back as committed, w added
            app.wait_until(lambda: document.line_changes == [(2, 1, "added")], 5)
    finally:
        window.close()


_OFF = "Git is off: activate to trust this folder"


def test_an_untrusted_repository_asks_first_and_runs_no_git(repo):
    window = build_window(open_workspace(repo))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.trust_popup.open, 5)
            assert _labels(window) == [_OFF]
            assert window.git_branch.value == ""
            assert _tree_label(window, "a.py") == "a.py"
            window.git_fetch.value += 1
            app.wait_until(lambda: "Trust this folder first" in window.status.value, 5)
    finally:
        window.close()


def test_trusting_the_folder_turns_git_on_and_is_remembered(repo):
    window = build_window(open_workspace(repo))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.trust_popup.open, 5)
            window.trust_yes.value += 1
            app.wait_until(lambda: window.git_branch.value == "main", 5)
            assert not window.trust_popup.open
            assert "  M a.py" in _labels(window)
    finally:
        window.close()
    assert Trust().trusts(repo)


def test_not_now_keeps_git_off_and_the_changes_row_asks_again(repo):
    window = build_window(open_workspace(repo))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.trust_popup.open, 5)
            window.trust_no.value += 1
            app.wait_until(lambda: not window.trust_popup.open, 5)
            window.git_rows_source.activate(0)
            app.wait_until(lambda: window.trust_popup.open, 5)
    finally:
        window.close()
    assert not Trust().trusts(repo)
