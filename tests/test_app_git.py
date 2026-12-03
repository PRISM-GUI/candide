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


# --- pull requests, through a fake gh: local bare repositories stand in for GitHub ---------------

_FAKE_GH = """#!{python}
import json, os, sys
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
            {"nameWithOwner": "alice/candide", "isFork": True, "parent": {"name": "candide", "owner": {"login": "PRISM-GUI"}}}
        )
    },
    "pr create": {"out": "https://github.com/PRISM-GUI/candide/pull/13"},
}


def _fake_gh(tmp_path, monkeypatch, outputs):
    import json
    import sys

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    (tmp_path / "gh_outputs.json").write_text(json.dumps(outputs))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_FAKE_LOG", str(tmp_path / "gh_log.jsonl"))
    monkeypatch.setenv("GH_FAKE_OUTPUTS", str(tmp_path / "gh_outputs.json"))


def _gh_calls(tmp_path):
    import json

    log = tmp_path / "gh_log.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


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


_PR_ROW = "  #12 Fix the parser — bob ✓"


def test_the_open_pull_requests_show_in_changes(tmp_path, monkeypatch):
    window = build_window(open_workspace(_on_github(tmp_path, monkeypatch)))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _PR_ROW in _labels(window), 5)
            assert "Pull Requests (1)" in _labels(window)
    finally:
        window.close()


def test_gh_logged_out_says_what_to_run(tmp_path, monkeypatch):
    outputs = {**_GH_OUTPUTS, "auth status": {"code": 1}}
    window = build_window(open_workspace(_on_github(tmp_path, monkeypatch, outputs)))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: "  gh is not logged in: run gh auth login" in _labels(window), 5)
    finally:
        window.close()


def test_check_out_runs_gh_pr_checkout_on_the_selected_pull_request(tmp_path, monkeypatch):
    window = build_window(open_workspace(_on_github(tmp_path, monkeypatch)))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: _PR_ROW in _labels(window), 5)
            window.git_rows.selected = _labels(window).index(_PR_ROW)
            window.git_pr_checkout.value += 1
            app.wait_until(lambda: ["pr", "checkout", "12"] in _gh_calls(tmp_path), 5)
    finally:
        window.close()


def test_a_new_pull_request_shows_its_target_then_pushes_and_opens_it_there(tmp_path, monkeypatch):
    root = _on_github(tmp_path, monkeypatch)
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value.startswith("main"), 5)
            window.git_pr_new.value += 1
            app.wait_until(lambda: window.pr_target.value == "alice:main → PRISM-GUI/candide:main", 5)
            assert window.pr_popup.open
            window.pr_base.value = "dev"
            app.wait_until(lambda: window.pr_target.value == "alice:main → PRISM-GUI/candide:dev", 5)
            window.pr_create.value += 1
            app.wait_until(lambda: window.status.value == "Write a title first", 5)
            window.pr_title.value = "Add x"
            window.pr_draft.value = True
            window.pr_create.value += 1
            app.wait_until(lambda: any(c[:2] == ["pr", "create"] for c in _gh_calls(tmp_path)), 5)
            app.wait_until(lambda: not window.pr_popup.open, 5)
    finally:
        window.close()
    create = next(c for c in _gh_calls(tmp_path) if c[:2] == ["pr", "create"])
    assert create[create.index("--repo") + 1] == "PRISM-GUI/candide"
    assert create[create.index("--head") + 1] == "alice:main"
    assert create[create.index("--base") + 1] == "dev"
    assert create[create.index("--title") + 1] == "Add x"
    assert "--draft" in create
    assert subprocess.run(
        ["git", "--git-dir", str(tmp_path / "alice.git"), "rev-parse", "main"], capture_output=True
    ).returncode == 0


def test_a_new_pull_request_without_gh_says_how_to_get_it(tmp_path, monkeypatch):
    window = build_window(open_workspace(_on_github(tmp_path, monkeypatch)))
    (tmp_path / "bin" / "gh").unlink()
    try:
        with prism.headless(window, timeout=10) as app:
            app.wait_until(lambda: window.git_branch.value.startswith("main"), 5)
            window.git_pr_new.value += 1
            app.wait_until(lambda: window.pr_target.value == "gh is not installed: see https://cli.github.com", 5)
    finally:
        window.close()
