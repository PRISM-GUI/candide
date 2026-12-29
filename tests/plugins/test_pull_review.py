"""A pull request's changes, read from a real repository standing in for GitHub's."""

import json

import pytest

from candide.plugins.git import Git
from candide.plugins.github import GitHub
from candide.plugins.github_model import (
    Draft, LineComment, PullCommits, parse_line_comments, parse_pull_commits, review_request,
)
from candide.plugins.pull_review import PullFile, PullHunk, commentable, read_pull
from test_github import _calls, _canned, _git, _git_out, gh_env  # noqa: F401  (a fixture)


@pytest.fixture
def pulled(gh_env):  # noqa: F811
    """Pull request 9 of alice/candide, whose commits only the remote has; main moved on since."""
    root = gh_env.root
    _git(gh_env.fork, "config", "uploadpack.allowAnySHA1InWant", "true")
    (root / "f.txt").write_text("".join(f"{n}\n" for n in range(1, 21)))
    (root / "old.txt").write_text("a\nb\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "base")
    start = _git_out(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-b", "theirs")
    (root / "f.txt").write_text("".join(f"{n}\n" for n in range(1, 21) if n != 15).replace("3\n", "three\n", 1))
    (root / "old.txt").unlink()
    (root / "new.txt").write_text("hello\r\n", newline="\n")
    (root / "logo.png").write_bytes(b"\x89PNG\0\1")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "theirs")
    head = _git_out(root, "rev-parse", "HEAD")
    _git(root, "push", "alice", "HEAD:refs/pull/9/head")
    _git(root, "checkout", "main")
    _git(root, "commit", "--allow-empty", "-m", "moved on")
    _git(root, "push", "alice", "main")
    now = PullCommits("alice/candide", _git_out(root, "rev-parse", "HEAD"), head)
    _git(root, "branch", "-D", "theirs")
    return gh_env, now, start


def test_the_changes_since_the_branch_started_without_touching_the_users_files(pulled):
    env, now, start = pulled
    before = _git_out(env.root, "status", "--porcelain"), _git_out(env.root, "for-each-ref")
    pull = read_pull(GitHub(env.root), 9, now, now.head)
    assert (pull.base, pull.head, pull.number) == (start, now.head, 9)
    files = {file.path: file for file in pull.files}
    assert {path: file.kind for path, file in files.items()} == {
        "f.txt": "modified", "logo.png": "new", "new.txt": "new", "old.txt": "deleted",
    }
    assert files["f.txt"].hunks == (PullHunk(3, 1, 3, 1, ("3",)), PullHunk(15, 1, 14, 0, ("15",)))
    assert files["new.txt"].text == "hello\n" and files["logo.png"].text is None
    assert files["old.txt"].text == "" and files["old.txt"].hunks[0].removed == ("a", "b")
    assert before == (_git_out(env.root, "status", "--porcelain"), _git_out(env.root, "for-each-ref"))


def test_no_setting_of_the_project_hides_a_change(pulled):
    env, now, _start = pulled
    (env.root / ".gitattributes").write_text("* -diff\n")
    files = {file.path: file for file in read_pull(GitHub(env.root), 9, now, now.head).files}
    assert len(files["f.txt"].hunks) == 2


def test_a_file_whose_changes_cannot_be_read_stops_the_review(pulled, monkeypatch):
    env, now, _start = pulled
    run = Git._run_bytes
    monkeypatch.setattr(Git, "_run_bytes", lambda git, argv, *a: (128, b"", b"bad object") if "-U0" in argv else run(git, argv, *a))
    with pytest.raises(RuntimeError, match="bad object"):
        read_pull(GitHub(env.root), 9, now, now.head)


def test_an_older_version_is_read_after_a_force_push(pulled, tmp_path):
    env, now, _start = pulled
    _git(env.root, "push", "-f", "alice", "main:refs/pull/9/head")
    newer = PullCommits(now.repository, now.base, now.base)
    pull = read_pull(GitHub(env.root), 9, newer, now.head)
    assert pull.head == now.head and len(pull.files) == 4


def test_the_commit_github_named_is_fetched_though_the_pull_request_moved(pulled):
    env, now, _start = pulled
    _git(env.root, "push", "-f", "alice", "main:refs/pull/9/head")
    _git(env.root, "reflog", "expire", "--expire=now", "--all")
    _git(env.root, "gc", "--prune=now")  # the commit only the remote has is gone from here
    pull = read_pull(GitHub(env.root), 9, now, now.head)
    assert pull.head == now.head and len(pull.files) == 4


def test_a_repository_that_is_no_remote_is_refused(pulled):
    env, now, _start = pulled
    with pytest.raises(RuntimeError, match="no git remote is eve/x"):
        read_pull(GitHub(env.root), 9, PullCommits("eve/x", now.base, now.head), now.head)


def test_a_comment_goes_on_one_change_and_the_lines_around_it():
    text = "".join(f"{n}\n" for n in range(1, 41))
    near = PullHunk(10, 1, 10, 1, ("x",)), PullHunk(16, 1, 16, 1, ("x",)), PullHunk(30, 1, 30, 0, ("x",))
    file = PullFile("f", "modified", text, near)
    assert commentable(file, 7, 7) and commentable(file, 19, 19) and commentable(file, 10, 16)
    assert not commentable(file, 6, 6) and not commentable(file, 20, 20) and not commentable(file, 16, 30)
    assert commentable(file, 28, 33) and not commentable(file, 34, 34)
    assert not commentable(PullFile("f", "deleted", "", (PullHunk(1, 2, 0, 0, ("a", "b")),)), 1, 1)
    end = PullFile("f", "modified", "a\nb\n", (PullHunk(2, 1, 2, 1, ("x",)),))
    assert commentable(end, 2, 2) and not commentable(end, 3, 3)


def test_what_github_says_and_is_told(gh_env):  # noqa: F811
    view = {"url": "https://github.com/alice/candide/pull/9", "baseRefOid": "b", "headRefOid": "h"}
    assert parse_pull_commits(json.dumps(view)) == PullCommits("alice/candide", "b", "h")
    said = {"user": {"login": "bob"}, "created_at": "2026-12-01T10:00:00Z", "body": "why?", "path": "f", "side": "LEFT", "line": 4}
    gone = {**said, "user": None, "line": None, "author_association": "NONE"}
    lines = json.dumps(said) + "\n" + json.dumps(gone) + "\n"
    first, second = parse_line_comments(lines)
    assert first == LineComment("bob", "2026-12-01", "why?", "f", "LEFT", 4) and second.line is None
    assert second.association == "NONE"
    drafts = [Draft("f", "RIGHT", 5, "here", 3), Draft("g", "LEFT", 1, "there")]
    assert json.loads(review_request("h", "Request changes", "no", drafts)) == {
        "commit_id": "h",
        "event": "REQUEST_CHANGES",
        "body": "no",
        "comments": [
            {"path": "f", "side": "RIGHT", "line": 5, "body": "here", "start_line": 3, "start_side": "RIGHT"},
            {"path": "g", "side": "LEFT", "line": 1, "body": "there"},
        ],
    }
    _canned(gh_env, **{"pulls/9/reviews": {"out": "https://github.com/x"}, "pulls/9/comments": {"out": lines}})
    github = GitHub(gh_env.root)
    assert github.send_review("alice/candide", 9, "h", "Approve", "", [])[0]
    assert len(github.line_comments("alice/candide", 9)) == 2
    sent, _read = _calls(gh_env)
    assert sent[:5] == ["api", "--method", "POST", "repos/alice/candide/pulls/9/reviews", "--input"]
