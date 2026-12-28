"""The window's side of a version control that is not git: the Changes panel with its rows and its letters, the commit,
the diffs, and the question before a discard. A fake program stands for the control."""

import contextlib
import shutil
import subprocess

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace

from conftest import fake_calls, write_fake_version_control

DISCARD = "Discard changes\u2026"
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
_ROWS = [("M", "a.py", ""), ("D", "gone.py", ""), ("?", "new.py", "")]  # gone.py is not on the disk: deleted


def _rows(window):
    """Each changed file as it reads: its letter, its name, then what is dimmed after it. Read while the window's
    thread may show other rows: again then."""
    source = window.vs_rows_source
    for _again in range(5):
        with contextlib.suppress(IndexError):
            return [(source.icon(index), source.label(index), source.note(index)) for index in range(source.root_count())]
    return []


def _row_of(window, path):
    return [row[1] for row in _rows(window)].index(path)


def _tree_label(window, path):
    source = window.tree_source
    node = source.id_of(path)
    return f"{source.label(node)}  {source.note(node)}".rstrip()


def _chosen(window, label):
    """A right click on the selected row, then the item."""
    window._versions._menu_items()
    window._versions._menu_choice(label)


def _calls(fake, name):
    return [call for call in fake_calls(fake.log) if call[1][:1] == [name]]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    return write_fake_version_control(tmp_path, monkeypatch)


def test_the_window_shows_the_changes_of_another_version_control(fake):
    window = build_window(open_workspace(fake.root))
    try:
        assert dict((name, title) for name, title, _build in window.core.panels.entries())["versions"] == "Fake"
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) == _ROWS, 5)
            assert window.vs_branch.value == "default"
            assert _tree_label(window, "a.py") == "a.py  M"
            assert _tree_label(window, "new.py") == "new.py  ?"
            assert window.vs_none.value == ""
            assert window.vs_history_source.label(0) == "first change"
            assert window.vs_history_source.note(0).startswith("Ana, 2024-01-01")
    finally:
        window.close()


def test_the_commit_button_takes_what_is_not_a_new_file(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) == _ROWS, 5)
            assert window.vs_commit.text == "Commit (2)"  # the file the control does not follow is not counted
            window.vs_message.value = "two words"
            window.vs_commit.value += 1
            app.wait_until(lambda: _calls(fake, "commit") != [], 5)
            ((_folder, words),) = _calls(fake, "commit")
            assert words == ["commit", "-m", "two words", "--", "a.py", "gone.py"]
            app.wait_until(lambda: window.vs_message.value == "" and window.status.value == "committed with mode 1", 5)
    finally:
        window.close()


def test_a_commit_without_a_message_asks_for_one(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) != [], 5)
            window.vs_commit.value += 1
            app.wait_until(lambda: "commit message" in window.status.value, 5)
            assert _calls(fake, "commit") == []
    finally:
        window.close()


def test_a_row_opens_the_diff_of_its_file(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) != [], 5)
            window.vs_rows_source.activate(_row_of(window, "a.py"))
            app.wait_until(lambda: "diff:a.py" in window.open_files.to_list(), 5)
            diff = window._git.diffs["diff:a.py"].text
            assert "-y = 2" in diff and "+y = 3" in diff
    finally:
        window.close()


def test_a_history_row_opens_the_diff_of_its_commit(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.vs_history_source.root_count() == 1, 5)
            window.vs_history_source.activate(0)
            app.wait_until(lambda: "diff:abc123" in window.open_files.to_list(), 5)
            assert "+x = 1" in window._git.diffs["diff:abc123"].text
    finally:
        window.close()


def test_discard_asks_first_and_then_takes_the_change(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) != [], 5)
            window.vs_rows.selected = _row_of(window, "a.py")
            _chosen(window, DISCARD)
            app.wait_until(lambda: window.discard_popup.open, 5)
            assert window.discard_text.value.startswith("Discard the changes to a.py?")
            assert _calls(fake, "discard") == []
            window.discard_yes.value += 1
            app.wait_until(lambda: _calls(fake, "discard") != [], 5)
            assert _calls(fake, "discard")[0][1] == ["discard", "a.py"]
    finally:
        window.close()


def test_discard_cancelled_takes_nothing(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) != [], 5)
            window.vs_rows.selected = _row_of(window, "a.py")
            _chosen(window, DISCARD)
            app.wait_until(lambda: window.discard_popup.open, 5)
            window.discard_no.value += 1
            app.wait_until(lambda: not window.discard_popup.open, 5)
            assert _calls(fake, "discard") == []
    finally:
        window.close()


def test_the_menu_of_a_row_offers_add_only_for_a_file_the_control_does_not_follow(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) != [], 5)
            window.vs_rows.selected = _row_of(window, "a.py")
            assert window._versions._menu_items() == ["Open diff", "Open file", DISCARD]
            window.vs_rows.selected = _row_of(window, "new.py")
            assert window._versions._menu_items() == ["Open diff", "Open file", "Add", DISCARD]
            _chosen(window, "Add")
            app.wait_until(lambda: _calls(fake, "add") != [], 5)
            assert _calls(fake, "add")[0][1] == ["add", "new.py"]
    finally:
        window.close()


def test_an_untrusted_folder_says_so_and_runs_nothing(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch, trusted=False)
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.vs_none.value == "Trust this folder to see its changes", 5)
            assert _rows(window) == []
            window.vs_message.value = "why"
            window.vs_commit.value += 1
            app.wait_until(lambda: window.status.value == "Trust this folder to see its changes", 5)
            assert not fake.log.exists()
    finally:
        window.close()


def test_a_project_in_a_git_repository_has_no_versions_panel(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch)
    (fake.root / ".git").mkdir()
    window = build_window(open_workspace(fake.root))
    try:
        names = [name for name, _title, _build in window.core.panels.entries()]
        assert "versions" not in names
    finally:
        window.close()


def test_a_program_that_is_not_installed_says_so_and_runs_nothing(tmp_path, monkeypatch):
    fake = write_fake_version_control(tmp_path, monkeypatch, installed=False)
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.vs_none.value != "", 5)
            assert window.vs_none.value == "fakevc is not installed: https://example.com/downloads"
            assert _rows(window) == []
            assert not fake.log.exists()
    finally:
        window.close()


def test_a_control_whose_file_names_no_history_reads_an_open_file_again_on_each_look(tmp_path, monkeypatch):
    """Without a history there is nothing to tell that a commit happened: what the open file was committed as is read
    again each time, or the bars beside it would keep a text that is no longer its."""
    fake = write_fake_version_control(tmp_path, monkeypatch, history=False)
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) == _ROWS, 5)
            window.open_file("a.py")
            app.wait_until(lambda: _calls(fake, "cat") != [], 5)
            before = len(_calls(fake, "cat"))
            window._post(window._versions.refresh)
            app.wait_until(lambda: len(_calls(fake, "cat")) > before, 5)
    finally:
        window.close()


@needs_git
def test_a_version_control_nearer_than_git_leaves_the_tree_letters_to_git(tmp_path, monkeypatch):
    """A `.hg` in the project and a `.git` one folder above: both panels are there, and the tree shows git's letters."""
    subprocess.run(["git", "init", "-b", "main", str(tmp_path)], check=True, capture_output=True)
    fake = write_fake_version_control(tmp_path, monkeypatch)
    subprocess.run(["git", "add", str(fake.root / "a.py")], cwd=tmp_path, check=True, capture_output=True)
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _rows(window) == _ROWS, 5)
            app.wait_until(lambda: _tree_label(window, "a.py") == "a.py  A", 5)
            shown = []
            window._post(
                lambda: (
                    window._versions._show_changes([("a.py", "M")]),
                    shown.append(_tree_label(window, "a.py")),
                )
            )
            app.wait_until(lambda: shown != [], 5)
            assert shown == ["a.py  A"]
    finally:
        window.close()


def test_the_bars_of_an_open_file_follow_what_is_typed_before_it_is_saved(fake):
    window = build_window(open_workspace(fake.root))
    try:
        with prism.headless(window, timeout=10) as app:
            window.open_file("a.py")
            app.wait_until(lambda: window.current_path == "a.py", 5)
            document = window._documents["a.py"]
            app.wait_until(lambda: document.line_changes == [(1, 1, "modified")], 5)
            document.set_text(chr(10).join(["x = 1", "y = 2", "w = 4", ""]))  # y as it was committed, w added
            app.wait_until(lambda: document.line_changes == [(2, 1, "added")], 5)
    finally:
        window.close()
