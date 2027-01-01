"""The window's git side: branch in the status bar, tree letters, the Git panel, diff tabs and
the changed-line bars, on real repositories made in tmp_path."""

import contextlib
import os
import shutil
import subprocess
from types import SimpleNamespace

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.git_view import ADD, Row, menu_items
from candide.ui.log_window import MARK


def _git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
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


def _choose(window, label):
    """A right click on the selected row, then the item."""
    window._git._menu_items()
    window._git._menu_choice(label)


def _labels(window):
    """Each row as it reads: its letter, its text, then what is dimmed after it. Read here while the window's thread may put other rows: again then."""
    source = window.git_rows_source
    for _again in range(5):
        with contextlib.suppress(IndexError):
            return [_read(source, index) for index in range(source.root_count())]
    return []


def _read(source, index):
    letter, note = source.icon(index), source.note(index)
    text = f"  {letter} {source.label(index)}" if letter else source.label(index)
    return f"{text} — {note}" if note else text


def _tree_label(window, path):
    source = window.tree_source
    node = source.id_of(path)
    return f"{source.label(node)}  {source.note(node)}".rstrip()


def test_the_window_shows_the_branch_the_letters_and_the_changes(trusted):
    window = build_window(open_workspace(trusted))
    try:
        assert "git" in [
            name for name, _title, _build in window.core.panels.entries()
        ]
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value == "main", 5)
            assert _tree_label(window, "a.py") == "a.py  M"
            assert _tree_label(window, "new.py") == "new.py  ?"
            assert _labels(window) == ["Changes (2)", "  M a.py", "  ? new.py"]
    finally:
        window.close()


def test_with_nothing_changed_it_says_so_once_git_was_asked(trusted):
    subprocess.run(["git", "-C", str(trusted), "stash", "--include-untracked", "-q"], check=True)
    subprocess.run(["git", "-C", str(trusted), "stash", "drop", "-q"], check=True)
    window = build_window(open_workspace(trusted))
    try:
        assert window.git_none.value == ""
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_none.value == "No changes", 5)
            assert _labels(window) == []
    finally:
        window.close()


def test_no_repository_no_changes_panel(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    window = build_window(open_workspace(tmp_path))
    try:
        assert "git" not in [
            name for name, _title, _build in window.core.panels.entries()
        ]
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
            assert "-y = 2\n+y = 3" in diff.text
            window.open_files.erase(window.open_files.to_list().index("diff:a.py"))
            app.wait_until(lambda: window._git.diffs == {}, 5)
    finally:
        window.close()


def test_gits_own_lines_stay_hidden_in_a_diff_that_opens_and_from_change_to_change(trusted):
    """A fold opens when the caret is in it, and a document begins with its caret on the first line."""
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.activate(_labels(window).index("  M a.py"))
            app.wait_until(lambda: window._git.parts.has("diff:a.py"), 5)
            key = "diff:a.py"
            diff, hidden = window._git.diffs[key], [fold[:2] for fold in window._git.parts._shown[key].folds]
            app.wait_until(lambda: [tuple(fold[:2]) for fold in diff.folds] == hidden, 5)
            window._post(lambda: (diff.set_caret(diff.text.count("\n"), 0), window._git.parts.step(False)))
            app.wait_until(lambda: diff.caret[0] == hidden[0][1], 5)
            assert [tuple(fold[:2]) for fold in diff.folds] == hidden and diff.phantom_lines[0][0] == 0  # Stage is above the fold
    finally:
        window.close()


def test_stage_then_commit_empties_the_changes(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_message.value = "change y"
            window.git_commit.value += 1
            app.wait_until(lambda: _labels(window) == ["Changes (1)", "  ? new.py"], 5)
            assert window.git_message.value == ""
    finally:
        window.close()


def test_ctrl_enter_in_the_message_commits(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_message.value = "change y"
            window._post(lambda: (window._reveal_panel("git"), window.git_message.focus()))
            app.wait_until(lambda: window.layout.auto_open == "git", 5)
            app.press_keys(["Ctrl+Enter"])
            app.wait_until(lambda: _labels(window) == ["Changes (1)", "  ? new.py"], 5)
    finally:
        window.close()


def test_staging_with_a_message_written_commits_nothing(trusted):
    """The button says how many files are staged: a change of its text is no click."""
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_message.value = "not yet"
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: window.git_commit.text == "Commit (1 staged)", 5)
            with pytest.raises(TimeoutError):
                app.wait_until(lambda: "Staged (1)" not in _labels(window), 1)
            assert window.git_message.value == "not yet"
    finally:
        window.close()


def test_a_row_button_unstages_its_row_while_another_is_selected(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  ? new.py")
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 0)
            app.wait_until(
                lambda: (
                    "  M a.py" in _labels(window)
                    and "Staged" not in " ".join(_labels(window))
                ),
                5,
            )
    finally:
        window.close()


def test_the_commit_button_counts_the_staged_files(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            assert window.git_commit.text == "Commit all (2)" and not window.git_commit.primary
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: window.git_commit.text == "Commit (1 staged)", 5)
            assert window.git_commit.primary
            window.git_message.value = "change y"
            window.git_commit.value += 1
            app.wait_until(
                lambda: (
                    _labels(window) == ["Changes (1)", "  ? new.py"]
                    and window.git_commit.text == "Commit all (1)"
                ),
                5,
            )
    finally:
        window.close()


def test_a_click_on_the_row_glyph_reaches_its_run_action(trusted, monkeypatch):
    """The glyph is only drawn on a hovered or selected row: select it first, then click
    the drawn glyph; PRISM's real click path must reach run_action for that row. The 400x300
    click snapshot is too small for the whole window's dock to give the tree a row viewport,
    so the window's own Changes tree field is clicked in a view of its own."""
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")

        # Outside the app: the glyph click goes through PRISM's real tree to run_action.
        class Clicks(prism.Model):
            rows = window.git_rows

            def view(self, vb):
                vb.tree(self.rows, detail=False, filter=True)

        chosen = []
        monkeypatch.setattr(
            window.git_rows_source,
            "choose",
            lambda row, label: chosen.append((row, label)),
        )
        prism._click(Clicks(), ADD)
        assert chosen == [(Row("a.py", ("file", "a.py", False), letter="M"), "Stage")]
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


def test_git_init_offers_the_panel_and_ends_no_agent(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    Trust().trust(root)
    window = build_window(open_workspace(root))
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=10) as app:
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            app.wait_until(lambda: window.of_there.value and "git repository now" in window.of_text.value, 10)
            monkeypatch.setattr(window.core.agents, "running", lambda: [SimpleNamespace(ended=False)])
            window.of_yes.value += 1
            app.wait_until(lambda: "first" in window.status.value, 5)
            assert not window.reopening
            monkeypatch.undo()
            window.of_yes.value += 1
            with pytest.raises(RuntimeError, match="app quit"):
                app.wait_until(lambda: False, 5)
    finally:
        window.close()
    assert window.reopening


def test_trusting_opens_the_folder_again_when_nothing_would_be_lost(repo):
    window = build_window(open_workspace(repo))
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.trust_popup.open, 5)
            window.trust_yes.value += 1
            with pytest.raises(RuntimeError, match="app quit"):
                app.wait_until(lambda: False, 5)
    finally:
        window.close()
    assert window.reopening and Trust().trusts(repo)


@pytest.mark.parametrize("busy", ["edits", "program"])
def test_trusting_keeps_the_window_that_has_edits_or_a_running_program(repo, busy):
    window = build_window(open_workspace(repo), repo / "a.py")
    window.may_reopen = True
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.trust_popup.open, 5)
            if busy == "edits":
                window._documents["a.py"].set_text("y = 1\n")
                app.wait_until(lambda: window.modified, 5)
            else:
                window.core.output.start("sleep", "run")
            window.trust_yes.value += 1
            app.wait_until(lambda: window.of_there.value and "opens again" in window.of_text.value, 5)
            app.wait_until(lambda: window.git_branch.value == "main", 5)
            window.of_yes.value += 1  # still busy
            app.wait_until(lambda: "first" in window.status.value and window.of_there.value, 5)
            assert not window.reopening
            if busy == "edits":
                window._post(window._save)
                app.wait_until(lambda: not window._modified, 5)
                window.of_yes.value += 1
                with pytest.raises(RuntimeError, match="app quit"):
                    app.wait_until(lambda: False, 5)
                assert window.reopening
    finally:
        window.close()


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


# --- pull requests, through a fake gh: local bare repositories stand in for GitHub ---------------

_FAKE_GH = """import json, os, sys
argv = sys.argv[1:]
with open(os.environ["GH_FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(argv) + chr(10))
with open(os.environ["GH_FAKE_OUTPUTS"], encoding="utf-8") as f:
    outputs = json.load(f)
joined = " ".join(argv)
for key, spec in outputs.items():
    if key in joined:
        print(spec.get("out", ""))
        sys.exit(spec.get("code", 0))
"""

_PULLS = [
    {
        "number": 12,
        "title": "Fix the parser",
        "author": {"login": "bob"},
        "headRefName": "fix",
        "isDraft": False,
        "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
    }
]
_GH_OUTPUTS = {
    "auth status": {},
    "pr list": {"out": __import__("json").dumps(_PULLS)},
    "api user": {"out": "alice"},
    "repo view": {
        "out": __import__("json").dumps(
            {
                "nameWithOwner": "alice/candide",
                "isFork": True,
                "parent": {"name": "candide", "owner": {"login": "PRISM-GUI"}},
            }
        )
    },
    "pr create": {"out": "https://github.com/PRISM-GUI/candide/pull/13"},
}


def _fake_gh(tmp_path, monkeypatch, outputs):
    import json

    from conftest import write_program

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_program(bin_dir, "gh", _FAKE_GH)
    (tmp_path / "gh_outputs.json").write_text(json.dumps(outputs))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_FAKE_LOG", str(tmp_path / "gh_log.jsonl"))
    monkeypatch.setenv("GH_FAKE_OUTPUTS", str(tmp_path / "gh_outputs.json"))


def _gh_calls(tmp_path):
    import json

    log = tmp_path / "gh_log.jsonl"
    return (
        [json.loads(line) for line in log.read_text().splitlines()]
        if log.exists()
        else []
    )


def _on_github(tmp_path, monkeypatch, outputs=_GH_OUTPUTS):
    """A trusted repository whose remotes name GitHub, rewritten to local bare repositories."""
    _fake_gh(tmp_path, monkeypatch, outputs)
    root = tmp_path / "work"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "a.py").write_text("x = 1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    for name, owner in (("origin", "PRISM-GUI"), ("alice", "alice")):
        bare = tmp_path / f"{owner}.git"
        _git(tmp_path, "init", "--bare", "-b", "main", str(bare))
        url = f"https://github.com/{owner}/candide.git"
        _git(root, "remote", "add", name, url)
        _git(root, "config", f"url.{bare}.insteadOf", url)
    Trust().trust(root)
    return root


def _pulls(window, app):
    """The GitHub panel's list of pull requests, its row chosen."""
    window._post(lambda: setattr(window.gh_kind, "value", 1))
    source = window.gh_rows_source
    app.wait_until(lambda: source.root_count() == 1 and source.label(0) == "#12 Fix the parser", 5)
    window._post(lambda: setattr(window.gh_rows, "selected", 0))
    app.wait_until(lambda: window.gh_rows.selected == 0, 5)


def _on_a_pull(tmp_path, monkeypatch, label, done):
    window = build_window(open_workspace(_on_github(tmp_path, monkeypatch)))
    try:
        with prism.headless(window, timeout=10) as app:
            _pulls(window, app)
            assert window._github._menu() == ["Open", "Review…", "Check out", "Give to an agent…", "Open in browser", "Copy link"]
            assert not any("Pull" in row or "#12" in row for row in _labels(window))  # not among the changes
            window._post(lambda: window._github._menu_chosen(label))
            app.wait_until(done, 5)
    finally:
        window.close()


def test_the_menu_of_a_pull_request_checks_it_out(tmp_path, monkeypatch):
    _on_a_pull(tmp_path, monkeypatch, "Check out", lambda: ["pr", "checkout", "12"] in _gh_calls(tmp_path))


def test_the_menu_of_a_pull_request_copies_its_link(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr("candide.ui.github_window.copy_text", copied.append)
    _on_a_pull(tmp_path, monkeypatch, "Copy link", lambda: copied == ["https://github.com/PRISM-GUI/candide/pull/12"])


def test_the_menu_of_a_pull_request_opens_it_in_the_browser(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    _on_a_pull(tmp_path, monkeypatch, "Open in browser", lambda: opened == ["https://github.com/PRISM-GUI/candide/pull/12"])


def test_a_new_pull_request_shows_its_target_then_pushes_and_opens_it_there(
    tmp_path, monkeypatch
):
    root = _on_github(tmp_path, monkeypatch)
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value.startswith("main"), 5)
            window.gh_new_pull.value += 1
            app.wait_until(
                lambda: window.pr_target.value == "alice:main → PRISM-GUI/candide:main",
                5,
            )
            assert window.pr_popup.open
            window.pr_base.value = "dev"
            app.wait_until(
                lambda: window.pr_target.value == "alice:main → PRISM-GUI/candide:dev",
                5,
            )
            window.pr_create.value += 1
            app.wait_until(lambda: window.status.value == "Write a title first", 5)
            window.pr_title.value = "Add x"
            window.pr_draft.value = True
            window.pr_create.value += 1
            app.wait_until(
                lambda: any(c[:2] == ["pr", "create"] for c in _gh_calls(tmp_path)), 5
            )
            app.wait_until(lambda: not window.pr_popup.open, 5)
    finally:
        window.close()
    create = next(c for c in _gh_calls(tmp_path) if c[:2] == ["pr", "create"])
    assert create[create.index("--repo") + 1] == "PRISM-GUI/candide"
    assert create[create.index("--head") + 1] == "alice:main"
    assert create[create.index("--base") + 1] == "dev"
    assert create[create.index("--title") + 1] == "Add x"
    assert "--draft" in create
    assert (
        subprocess.run(
            ["git", "--git-dir", str(tmp_path / "alice.git"), "rev-parse", "main"],
            capture_output=True,
        ).returncode
        == 0
    )


def test_a_new_pull_request_is_filled_from_the_commits_of_its_branch(tmp_path, monkeypatch):
    root = _on_github(tmp_path, monkeypatch)
    _git(root, "push", "origin", "main")

    def branch(name, *messages):
        _git(root, "checkout", "-b", name, "main")
        for message in messages:
            _git(root, "commit", "--allow-empty", "-m", message)

    branch("one", "Read odd lines\n\nThey were skipped.")
    window = build_window(open_workspace(root))
    written = lambda: (window.pr_title.value, window.pr_body.value)
    try:
        with prism.headless(window, timeout=20) as app:
            window.gh_new_pull.value += 1
            app.wait_until(lambda: written() == ("Read odd lines", "They were skipped."), 5)
            window.pr_cancel.value += 1
            app.wait_until(lambda: not window.pr_popup.open, 5)
            branch("wider_boxes", "a", "b")
            window.gh_new_pull.value += 1
            app.wait_until(lambda: written() == ("Wider boxes", "- a\n- b"), 5)
            window.pr_title.value = "Mine"
            window.pr_cancel.value += 1
            app.wait_until(lambda: not window.pr_popup.open, 5)
            window.gh_new_pull.value += 1
            app.wait_until(lambda: "PRISM-GUI/candide:main" in window.pr_target.value, 5)
            assert written() == ("Mine", "- a\n- b")  # what the user wrote stays
            window.pr_create.value += 1
            app.wait_until(lambda: written() == ("", "") and any(c[:2] == ["pr", "create"] for c in _gh_calls(tmp_path)), 5)
    finally:
        window.close()


def test_a_new_pull_request_without_gh_says_how_to_get_it(tmp_path, monkeypatch):
    root = _on_github(tmp_path, monkeypatch)
    tools = tmp_path / "bin"  # the only folder on the PATH: this machine may have a gh of its own
    for program in tools.glob("gh*"):
        program.unlink()  # before a window: it starts gh, and Windows cannot remove a program that runs
    window = build_window(open_workspace(root))
    git = shutil.which("git")
    if os.name == "nt":  # git.exe needs the files beside it; gh has a folder of its own
        monkeypatch.setenv("PATH", os.path.dirname(git))
    else:
        (tools / "git").symlink_to(git)
        monkeypatch.setenv("PATH", str(tools))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value.startswith("main"), 5)
            window.gh_new_pull.value += 1
            app.wait_until(
                lambda: (
                    window.pr_target.value
                    == "gh is not installed: see https://cli.github.com"
                ),
                5,
            )
    finally:
        window.close()


# --- the right-click menu on the Changes rows -------------------------------------------------


class _ChangeRows:
    """A flat tree of the given Rows, for a click test outside the window."""

    def __init__(self, rows):
        self._rows = rows

    def root_count(self):
        return len(self._rows)

    def root_at(self, index):
        return index + 1

    def child_count(self, _node):
        return 0

    def child_at(self, _node, _index):
        return 0

    def label(self, node):
        return self._rows[node - 1].label

    def has_children(self, _node):
        return False


def test_a_right_pressed_changes_row_is_selected_and_gets_its_items():
    """The click mechanism: the right press selects the row, and on_open answers with its items."""
    rows = [
        Row("Changes (1)", None),
        Row("  M a.py", ("file", "a.py", False)),
    ]
    seen = []
    source = _ChangeRows(rows)

    class Probe(prism.Model):
        rows = prism.tree_field(source)
        menu = prism.context_menu([])

        def view(self, vb):
            vb.tree(self.rows)
            vb.context_menu(self.menu)

    probe = Probe()
    probe.menu.on_open(
        lambda: seen.append(
            (probe.rows.selected, menu_items(rows[probe.rows.selected - 1]))
        )
    )
    prism._click(probe, "  M a.py", right=True)
    assert seen == [
        (
            2,
            [
                "Open diff",
                "Open file",
                "Stage",
                "Discard changes",
                "-",
                "Copy path",
                "Show in Files",
            ],
        )
    ]


def test_the_menu_of_a_selected_file_row_offers_its_items(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            assert window._git._menu_items() == [
                "Open diff",
                "Open file",
                "Stage",
                "Discard changes",
                "-",
                "Copy path",
                "Show in Files",
            ]
    finally:
        window.close()


def test_the_menu_of_a_staged_file_row_offers_unstage(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            assert window._git._menu_items() == [
                "Open diff",
                "Open file",
                "Unstage",
                "Discard changes",
                "-",
                "Copy path",
                "Show in Files",
            ]
    finally:
        window.close()


def test_the_menu_of_the_changes_heading_offers_stage_all(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("Changes (2)")
            assert window._git._menu_items() == ["Review changes", "Stage all"]
    finally:
        window.close()


def _incoming_repository(tmp_path, monkeypatch):
    """The GitHub repository with one upstream commit the work tree has not fetched yet."""
    root = _on_github(tmp_path, monkeypatch)
    scratch = tmp_path / "scratch"
    _git(tmp_path, "clone", str(tmp_path / "PRISM-GUI.git"), str(scratch))
    _git(scratch, "config", "user.name", "Test")
    _git(scratch, "config", "user.email", "test@example.com")
    (scratch / "b.py").write_text("b = 1\n")
    _git(scratch, "add", "-A")
    _git(scratch, "commit", "-m", "second")
    _git(scratch, "push", "origin", "main")
    _git(root, "fetch", "origin")
    _git(root, "branch", "--set-upstream-to=origin/main", "main")
    return root


def test_the_menu_of_an_incoming_commit_row_offers_its_items(tmp_path, monkeypatch):
    window = build_window(open_workspace(_incoming_repository(tmp_path, monkeypatch)))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(
                lambda: any("second — Test" in label for label in _labels(window)), 5
            )
            window.git_rows.selected = next(
                i for i, label in enumerate(_labels(window)) if "second — Test" in label
            )
            assert window._git._menu_items() == ["Open diff", "Copy hash"]
    finally:
        window.close()


def test_the_menu_open_diff_of_a_commit_and_copy_hash(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr(
        "candide.ui.git_window.copy_text", lambda text: copied.append(text) or True
    )
    window = build_window(open_workspace(_incoming_repository(tmp_path, monkeypatch)))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(
                lambda: any("second — Test" in label for label in _labels(window)), 5
            )
            index = next(
                i for i, label in enumerate(_labels(window)) if "second — Test" in label
            )
            window.git_rows.selected = index
            sha = window._git._rows[index].target[1]
            _choose(window, "Open diff")
            app.wait_until(lambda: f"diff:{sha}" in window.open_files.to_list(), 5)
            _choose(window, "Copy hash")
            assert copied == [sha]
    finally:
        window.close()


def test_the_menu_stage_item_stages_the_selected_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Stage")
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
    finally:
        window.close()


def test_the_menu_unstage_item_unstages_the_selected_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows_source.run_action(_labels(window).index("  M a.py"), 1)
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Unstage")
            app.wait_until(
                lambda: (
                    "  M a.py" in _labels(window)
                    and "Staged" not in " ".join(_labels(window))
                ),
                5,
            )
    finally:
        window.close()


def test_the_menu_open_file_item_opens_the_selected_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Open file")
            app.wait_until(lambda: window.current_path == "a.py", 5)
    finally:
        window.close()


def test_the_menu_open_diff_item_opens_a_diff_tab(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Open diff")
            app.wait_until(lambda: "diff:a.py" in window.open_files.to_list(), 5)
    finally:
        window.close()


def test_the_menu_discard_asks_and_restores_the_changed_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Discard changes")
            app.wait_until(lambda: window.discard_popup.open, 5)
            assert (
                window.discard_text.value
                == "Discard the changes to a.py? What it was stays in its history."
            )
            window.discard_yes.value += 1
            app.wait_until(lambda: _labels(window) == ["Changes (1)", "  ? new.py"], 5)
            assert (trusted / "a.py").read_text() == "x = 1\ny = 2\n"
    finally:
        window.close()


def test_the_menu_discard_cancel_keeps_the_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Discard changes")
            app.wait_until(lambda: window.discard_popup.open, 5)
            window.discard_no.value += 1
            app.wait_until(lambda: not window.discard_popup.open, 5)
    finally:
        window.close()
    assert (trusted / "a.py").read_text() == "x = 1\ny = 3\n"
    assert "  M a.py" in _labels(window)


def test_the_menu_discard_deletes_an_untracked_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  ? new.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  ? new.py")
            _choose(window, "Discard changes")
            app.wait_until(
                lambda: (
                    window.discard_text.value
                    == "Discard the changes to new.py? What it was stays in its history."
                ),
                5,
            )
            window.discard_yes.value += 1
            app.wait_until(lambda: not (trusted / "new.py").exists(), 5)
    finally:
        window.close()


def test_the_menu_show_in_files_selects_the_file_in_the_tree(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Show in Files")
            app.wait_until(
                lambda: window.files.selected == window.tree_source.id_of("a.py"), 5
            )
    finally:
        window.close()


def test_the_menu_copy_path_copies_the_selected_path(trusted, monkeypatch):
    copied = []
    monkeypatch.setattr(
        "candide.ui.git_window.copy_text", lambda text: copied.append(text) or True
    )
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  M a.py")
            _choose(window, "Copy path")
            assert copied == ["a.py"]
    finally:
        window.close()


def test_the_menu_stage_all_on_the_changes_heading_stages_everything(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  M a.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("Changes (2)")
            _choose(window, "Stage all")
            app.wait_until(lambda: "Staged (2)" in _labels(window), 5)
    finally:
        window.close()


def _history(trusted):
    _git(trusted, "add", "-A")
    _git(trusted, "commit", "-m", "second")
    return build_window(open_workspace(trusted))


def test_the_history_tab_lists_the_commits_and_what_the_chosen_one_changed(trusted):
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 2)
            assert [window.log_table.cell_text(row, 0) for row in (0, 1)] == ["second", "first"]
            assert window.log_table.cell_graph(0, 0)["labels"] == [("main", 0)]
            window.log_rows.selection = [0]
            app.wait_until(lambda: window.log_files_source.root_count() == 2)
            assert "second" in window.log_text.text
            assert "Check out this commit" in window._git.log._menu()
            window.log_files_source.activate(0)
            app.wait_until(lambda: any(key.endswith(":a.py") for key in window.open_files.to_list()))
    finally:
        window.close()


def test_the_history_of_a_selection_and_two_commits_compared(trusted):
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 2)
            window._post(lambda: window._open("new.py"))
            app.wait_until(lambda: "new.py" in window._documents)
            window._post(lambda: window._go_chosen("History of these lines"))
            app.wait_until(lambda: window.log_title.value == "History of line 1 of new.py" and window.log_table.row_count() == 1)
            app.wait_until(lambda: window.log_churn.value.startswith("1 commit by "))
            log = window._git.log
            window._post(lambda: log.show(""))
            app.wait_until(lambda: window.log_table.row_count() == 2 and window.log_churn.value == "")
            window.log_rows.selection = [1]
            app.wait_until(lambda: log._chosen is not None and log._chosen.subject == "first")
            window._post(lambda: log._choose(MARK))
            app.wait_until(lambda: log._marked is not None)
            window.log_rows.selection = [0]
            app.wait_until(lambda: log._chosen.subject == "second")
            [label] = [label for label in log._menu() if label.startswith("Compare with ") and "my files" not in label]
            window._post(lambda: log._choose(label))
            name = f"{log._marked.sha[:7]}..{log._chosen.sha[:7]}"
            app.wait_until(lambda: any(key.endswith(name) for key in window.open_files.to_list()))
            window._post(lambda: log._choose("Compare with my files"))
            app.wait_until(lambda: any(key.endswith("..my files") for key in window.open_files.to_list()))
    finally:
        window.close()


def test_one_files_history_then_every_branch_again(trusted):
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 2)
            window._show_history("new.py")
            app.wait_until(lambda: window.log_table.row_count() == 1)
            assert window.git_kind.value == 1 and window.layout.auto_open == "git"
            assert not {"changes", "history"} & {name for name, _title, _build in window.core.panels.entries()}
            assert window.log_one_file.value and window.log_title.value == "History of new.py"
            assert window.log_table.cell_graph(0, 0)["lines"] == ()
            window._git.log.show("")
            app.wait_until(lambda: window.log_table.row_count() == 2)
    finally:
        window.close()


def test_a_click_on_the_bar_over_time_goes_to_that_day(trusted, monkeypatch):
    for name in ("GIT_COMMITTER_DATE", "GIT_AUTHOR_DATE"):
        monkeypatch.setenv(name, "2020-03-05T12:00:00")
    _git(trusted, "commit", "--allow-empty", "-m", "long ago")
    for name in ("GIT_COMMITTER_DATE", "GIT_AUTHOR_DATE"):
        monkeypatch.delenv(name)
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 3)
            assert window._git.log._timeline.periods == ()  # nobody looks at it yet
            log = window._git.log
            window._post(lambda: log.show(""))
            app.wait_until(lambda: log._timeline.periods)
            assert log._timeline.unit == "month"
            window._post(lambda: log._jump(0))
            app.wait_until(lambda: window.log_table.row_count() == 1)
            assert window.log_table.cell_text(0, 0) == "long ago"
            assert window.log_jumped.value and window.log_until.value == "Up to March 2020"
            window._post(lambda: log._show_until(0, ""))
            app.wait_until(lambda: window.log_table.row_count() == 3)
            assert not window.log_jumped.value
            window.log_query.value = "2020-03-05"
            app.wait_until(lambda: window.log_note.value.endswith("Enter: up to 2020-03-05"))
            window._post(lambda: log._go_to_date("2020-03-05"))  # the same from the keyboard
            app.wait_until(lambda: window.log_table.row_count() == 1 and window.log_until.value == "Up to 2020-03-05")
            assert window.log_query.value == ""
            window._post(lambda: log._go_to_date("2100-01"))
            app.wait_until(lambda: window.log_table.row_count() == 3 and not window.log_jumped.value)
            window._post(lambda: log._jump(0))
            app.wait_until(lambda: window.log_table.row_count() == 1)
            window._post(lambda: log.show("new.py"))  # another history starts at its newest
            app.wait_until(lambda: window.log_title.value == "History of new.py" and window.log_table.row_count() == 1)
            assert not window.log_jumped.value and window.log_table.cell_text(0, 0) == "second"
    finally:
        window.close()


def test_a_branch_made_from_an_old_commit_shows_in_the_history(trusted):
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 2)
            window.log_rows.selection = [1]
            app.wait_until(lambda: window._git.log._chosen is not None)
            window._git.log._choose("New branch here…")
            assert window.log_branch_popup.open
            window._git.log.name_given("retry")
            app.wait_until(lambda: window.log_table.cell_graph(1, 0)["labels"] == [("retry", 0)])
    finally:
        window.close()


def test_a_branch_is_made_then_left_from_the_branch_list(trusted):
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 2)
            assert window.git_branches.text.startswith("main")
            window.core.commands.run("window.switch_branch")
            app.wait_until(lambda: window.quick_open.open)
            assert window.quick_results.to_list() == ["New branch…", "Rename main…"]  # the one checked out is not offered
            window._post(lambda: window._quick.open_row(0))
            app.wait_until(lambda: window.log_branch_popup.open)
            window._post(lambda: window._git.log.name_given("idea"))
            app.wait_until(lambda: window.git_branch.value == "idea")
            window._post(window._git.branches.pick)
            app.wait_until(lambda: window.quick_open.open)
            assert window.quick_results.to_list()[1].startswith("main")
            window._post(lambda: window._quick.open_row(1))
            app.wait_until(lambda: window.git_branch.value == "main")
    finally:
        window.close()


def test_a_search_in_the_history_reads_the_older_commits_too(trusted, monkeypatch):
    monkeypatch.setattr("candide.ui.log_window.FIRST_PAGE", 1)
    monkeypatch.setattr("candide.ui.log_window._NEAR_THE_END", -100)  # nothing is read by scrolling
    window = _history(trusted)
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.log_table.row_count() == 1)
            window.log_query.value = "FIRST test"
            app.wait_until(lambda: window.log_note.value == "1 found")
            assert window.log_table.cell_text(0, 0) == "first"
            window.log_query.value = ""
            app.wait_until(lambda: window.log_table.row_count() == 2)
            assert window.log_note.value == ""
    finally:
        window.close()


def test_an_open_menu_keeps_its_row_when_the_rows_change(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  ? new.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  ? new.py")
            window._git._menu_items()
            (trusted / "b.py").write_text("y = 1\n")  # sorts before: another row is under the selection
            window._post(window._git.refresh)
            app.wait_until(lambda: "  ? b.py" in _labels(window), 5)
            window.git_rows.selected = _labels(window).index("  ? b.py")
            window._git._menu_choice("Stage")
            app.wait_until(lambda: "Staged (1)" in _labels(window), 5)
            assert "  A new.py" in _labels(window) and "  ? b.py" in _labels(window)
    finally:
        window.close()


def test_an_open_diff_follows_a_renamed_file(trusted):
    window = build_window(open_workspace(trusted))
    try:
        with prism.headless(window, timeout=20) as app:
            window._post(lambda: window._git._open_diff(("file", "a.py", False)))
            app.wait_until(lambda: window.current_file.value == "diff:a.py", 5)
            window._post(lambda: window._moves.rename("a.py", "n.py"))
            app.wait_until(lambda: window.status.value.startswith(("Renamed to", "Could not")), 15)
            assert window.status.value.startswith("Renamed to n.py")
            app.wait_until(lambda: window.current_file.value == "diff:n.py", 5)
            assert "diff:a.py" not in window.open_files.to_list()
            app.wait_until(lambda: "b/n.py" in window._git.diffs["diff:n.py"].text, 5)
            assert "a/a.py" in window._git.diffs["diff:n.py"].text  # against what git knows of it
    finally:
        window.close()
