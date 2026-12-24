"""The GitHub wrapper, tested against a fake `gh` on PATH and real git repositories."""

import json
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from conftest import write_program

from candide.plugins import github as github_module
from candide.plugins.github import GitHub
from candide.plugins.github_model import PrTarget

_REPO_VIEW = {
    "nameWithOwner": "alice/candide",
    "isFork": True,
    "parent": {"name": "candide", "owner": {"login": "PRISM-GUI"}},
}


def _git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _git_out(root, *args) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout.strip()


def _write_fake_gh(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    lines = [
        "import json, os, sys, time",
        "argv = sys.argv[1:]",
        'log_path = os.environ.get("GH_FAKE_LOG")',
        "if log_path:",
        '    with open(log_path, "a", encoding="utf-8") as f:',
        "        f.write(json.dumps(argv) + chr(10))",
        'out_path = os.environ.get("GH_FAKE_OUTPUTS")',
        "outputs = {}",
        "if out_path and os.path.exists(out_path):",
        '    with open(out_path, encoding="utf-8") as f:',
        "        outputs = json.load(f)",
        'joined = " ".join(argv)',
        "for key, spec in outputs.items():",
        "    if key in joined:",
        "        if spec.get('sleep'):",
        "            time.sleep(spec['sleep'])",
        "        print(spec.get('out', ''))",
        "        sys.exit(spec.get('code', 0))",
        "sys.exit(0)",
    ]
    write_program(bin_dir, "gh", "\n".join(lines) + "\n")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_FAKE_LOG", str(tmp_path / "gh_log.jsonl"))
    monkeypatch.setenv("GH_FAKE_OUTPUTS", str(tmp_path / "gh_outputs.json"))


@pytest.fixture
def gh_env(tmp_path, monkeypatch):
    _write_fake_gh(tmp_path, monkeypatch)
    fork = tmp_path / "fork.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(fork))
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "f.txt").write_text("one\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    _git(root, "remote", "add", "alice", "https://github.com/alice/candide.git")
    _git(root, "remote", "add", "origin", "https://github.com/PRISM-GUI/candide.git")
    _git(
        root, "config", f"url.{fork}.insteadOf", "https://github.com/alice/candide.git"
    )
    return SimpleNamespace(
        root=root,
        fork=fork,
        log=tmp_path / "gh_log.jsonl",
        outputs=tmp_path / "gh_outputs.json",
    )


def _canned(env, **entries):
    env.outputs.write_text(json.dumps(entries))


def _calls(env):
    if not env.log.exists():
        return []
    return [json.loads(line) for line in env.log.read_text().splitlines() if line]


def _branch(name="my-branch", root=None):
    _git(root, "checkout", "-b", name)


def test_problem_without_gh_on_path(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    assert (
        GitHub(tmp_path).problem() == "gh is not installed: see https://cli.github.com"
    )


def test_problem_when_not_logged_in(gh_env):
    _canned(gh_env, **{"auth status": {"out": "", "code": 1}})

    assert GitHub(gh_env.root).problem() == "gh is not logged in: run gh auth login"


def test_problem_when_logged_in(gh_env):
    _canned(gh_env, **{"auth status": {"out": "Logged in as alice", "code": 0}})

    assert GitHub(gh_env.root).problem() is None


def test_pull_requests_are_parsed(gh_env):
    prs = [
        {
            "number": 1,
            "title": "One",
            "author": {"login": "alice"},
            "headRefName": "b1",
            "isDraft": False,
            "statusCheckRollup": [{"status": "COMPLETED", "conclusion": "SUCCESS"}],
        },
        {
            "number": 2,
            "title": "Two",
            "author": {"login": "bob"},
            "headRefName": "b2",
            "isDraft": True,
            "statusCheckRollup": None,
        },
    ]
    _canned(gh_env, **{"pr list": {"out": json.dumps(prs), "code": 0}})

    result = GitHub(gh_env.root).pull_requests()

    assert [pr.number for pr in result] == [1, 2]
    assert result[0].checks == "passing"
    assert result[1].checks == "none"
    assert result[1].draft


def test_pull_requests_raise_with_ghs_error(gh_env):
    _canned(gh_env, **{"pr list": {"out": "", "code": 1}})
    # The fake gh writes the exit code but no stderr; gh's message would be the stderr.
    with pytest.raises(RuntimeError):
        GitHub(gh_env.root).pull_requests()


def test_checkout_runs_gh_pr_checkout(gh_env):
    _canned(gh_env, **{"pr checkout": {"out": "Checked out pr-5", "code": 0}})

    ok, out = GitHub(gh_env.root).checkout(5)

    assert ok
    assert "pr-5" in out
    assert _calls(gh_env) == [["pr", "checkout", "5"]]


def test_target_of_a_fork(gh_env):
    _branch(root=gh_env.root)
    _canned(
        gh_env,
        **{
            "api user": {"out": "alice", "code": 0},
            "repo view": {"out": json.dumps(_REPO_VIEW), "code": 0},
        },
    )

    target = GitHub(gh_env.root).target("main")

    assert target == PrTarget(
        "alice",
        "PRISM-GUI/candide",
        "alice:my-branch",
        "main",
        "alice:my-branch → PRISM-GUI/candide:main",
    )


def test_without_a_base_the_target_is_the_parents_default_branch(gh_env):
    _branch(root=gh_env.root)
    parent = {"nameWithOwner": "PRISM-GUI/candide", "isFork": False, "parent": None}
    fork = {**_REPO_VIEW, "defaultBranchRef": {"name": "mine"}}
    _canned(
        gh_env,
        **{
            "api user": {"out": "alice"},
            "repo view alice/candide": {"out": json.dumps(fork)},
            "repo view PRISM-GUI/candide": {
                "out": json.dumps({**parent, "defaultBranchRef": {"name": "develop"}})
            },
        },
    )
    assert GitHub(gh_env.root).target("").base == "develop"


def test_a_pull_request_goes_to_the_fork_and_its_parent(gh_env):
    _git(gh_env.root, "remote", "add", "private", "https://github.com/alice/secret.git")
    target = PrTarget("alice", "prism-gui/candide", "alice:b", "main", "")
    assert GitHub(gh_env.root).remotes_of(target) == ["alice", "origin"]


def test_target_on_a_detached_head_raises(gh_env):
    sha = _git_out(gh_env.root, "rev-parse", "HEAD")
    _git(gh_env.root, "checkout", sha)
    _canned(
        gh_env,
        **{
            "api user": {"out": "alice", "code": 0},
            "repo view": {"out": json.dumps(_REPO_VIEW), "code": 0},
        },
    )

    with pytest.raises(RuntimeError, match="check out a branch first"):
        GitHub(gh_env.root).target("main")


def test_target_without_a_github_remote_raises(tmp_path, monkeypatch):
    _write_fake_gh(tmp_path, monkeypatch)
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "f.txt").write_text("one\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    (tmp_path / "gh_outputs.json").write_text(
        json.dumps({"api user": {"out": "alice", "code": 0}})
    )

    with pytest.raises(RuntimeError, match="no GitHub remote of yours"):
        GitHub(root).target("main")


def test_create_pushes_the_branch_and_opens_the_pr(gh_env):
    _branch(root=gh_env.root)
    (gh_env.root / "f.txt").write_text("one\ntwo\n")
    _git(gh_env.root, "add", "-A")
    _git(gh_env.root, "commit", "-m", "a change")
    _canned(
        gh_env,
        **{
            "pr create": {
                "out": "https://github.com/PRISM-GUI/candide/pull/1",
                "code": 0,
            }
        },
    )
    github = GitHub(gh_env.root)
    target = PrTarget(
        "alice",
        "PRISM-GUI/candide",
        "alice:my-branch",
        "main",
        "alice:my-branch → PRISM-GUI/candide:main",
    )

    ok, out = github.create(target, "A change", "A real change.", False)

    assert ok, out
    # The branch really landed in the bare fork.
    assert _git_out(gh_env.fork, "rev-parse", "--verify", "refs/heads/my-branch")
    # gh pr create was called with exactly the right target.
    create_calls = [call for call in _calls(gh_env) if call[:2] == ["pr", "create"]]
    assert len(create_calls) == 1
    argv = create_calls[0]
    assert argv[argv.index("--repo") + 1] == "PRISM-GUI/candide"
    assert argv[argv.index("--head") + 1] == "alice:my-branch"
    assert argv[argv.index("--base") + 1] == "main"
    assert "--draft" not in argv


def test_create_a_draft_passes_the_draft_flag(gh_env):
    _branch(root=gh_env.root)
    _canned(gh_env, **{"pr create": {"out": "ok", "code": 0}})
    target = PrTarget(
        "alice",
        "PRISM-GUI/candide",
        "alice:my-branch",
        "main",
        "x",
    )

    ok, _out = GitHub(gh_env.root).create(target, "t", "b", True)

    assert ok
    argv = next(call for call in _calls(gh_env) if call[:2] == ["pr", "create"])
    assert "--draft" in argv


def test_a_failing_push_never_calls_gh_pr_create(gh_env):
    # The push target (the bare fork, reached through insteadOf) does not exist.
    shutil.rmtree(gh_env.fork)
    _branch(root=gh_env.root)
    target = PrTarget(
        "alice",
        "PRISM-GUI/candide",
        "alice:my-branch",
        "main",
        "x",
    )
    _canned(gh_env, **{"pr create": {"out": "ok", "code": 0}})

    ok, _out = GitHub(gh_env.root).create(target, "t", "b", False)

    assert not ok
    assert [call for call in _calls(gh_env) if call[:2] == ["pr", "create"]] == []


def test_a_hanging_gh_times_out(gh_env, monkeypatch):
    monkeypatch.setattr(github_module, "_NETWORK_SECONDS", 0.2)
    _canned(gh_env, **{"pr checkout": {"out": "", "code": 0, "sleep": 5.0}})

    ok, out = GitHub(gh_env.root).checkout(5)

    assert not ok
    assert out == "timed out"


def test_on_github_only_with_a_github_remote(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    assert not GitHub(tmp_path).on_github()
    _git(tmp_path, "remote", "add", "local", str(tmp_path / "elsewhere.git"))
    assert not GitHub(tmp_path).on_github()
    _git(tmp_path, "remote", "add", "origin", "git@github.com:PRISM-GUI/candide.git")
    assert GitHub(tmp_path).on_github()


def test_without_gh_every_call_says_how_to_get_it(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    assert GitHub(tmp_path).checkout(3) == (False, "gh is not installed: see https://cli.github.com")
    with pytest.raises(RuntimeError, match="gh is not installed"):
        GitHub(tmp_path).target("main")


_THREAD = {
    "number": 7,
    "title": "Broken",
    "author": {"login": "bob"},
    "state": "OPEN",
    "body": "It fails",
    "url": "https://github.com/PRISM-GUI/candide/issues/7",
    "labels": [{"name": "bug"}],
    "comments": [{"author": {"login": "eve"}, "createdAt": "2026-12-01T10:00:00Z", "body": "same"}],
}


def test_issues_are_parsed(gh_env):
    issue = {k: _THREAD[k] for k in ("number", "title", "author", "labels")}
    _canned(gh_env, **{"issue list": {"out": json.dumps([{**issue, "assignees": [{"login": "alice"}]}])}})
    (found,) = GitHub(gh_env.root).issues()
    assert (found.number, found.author, found.labels, found.assignees) == (7, "bob", ("bug",), ("alice",))


def test_a_thread_has_its_comments_and_checks(gh_env):
    checks = [
        {"name": "build", "status": "COMPLETED", "conclusion": "FAILURE"},
        {"context": "docs", "state": "SUCCESS"},
    ]
    _canned(
        gh_env,
        **{
            "issue view 7": {"out": json.dumps({**_THREAD, "author": None})},
            "pr view 7": {"out": json.dumps({**_THREAD, "statusCheckRollup": checks})},
        },
    )
    github = GitHub(gh_env.root)
    issue = github.thread("issue", 7)
    assert issue.author == "ghost" and issue.checks == ()
    assert [(c.author, c.when, c.body) for c in issue.comments] == [("eve", "2026-12-01", "same")]
    assert github.thread("pr", 7).checks == (("build", "failing"), ("docs", "passing"))


def test_a_pull_request_says_who_its_reviewers_are_to_it(gh_env):
    comments = [{"author": {"login": "eve"}, "authorAssociation": "NONE", "createdAt": "2026-12-02T10:00:00Z", "body": "same"}]
    review = {"author": {"login": "ann"}, "authorAssociation": "MEMBER", "submittedAt": "2026-12-01T10:00:00Z", "body": "rename it"}
    reviews = [review, {**review, "body": ""}, {**review, "submittedAt": None}]  # an approval; one not sent yet
    _canned(gh_env, **{"pr view 7": {"out": json.dumps({**_THREAD, "comments": comments, "reviews": reviews})}})
    found = GitHub(gh_env.root).thread("pr", 7).comments
    assert [(c.author, c.association, c.body) for c in found] == [("ann", "MEMBER", "rename it"), ("eve", "NONE", "same")]


def test_a_read_that_fails_says_why(gh_env):
    _canned(gh_env, **{"issue list": {"code": 1}})
    with pytest.raises(RuntimeError, match="gh issue exited with code 1"):
        GitHub(gh_env.root).issues()


def test_a_comment_and_a_new_issue_are_sent_as_typed(gh_env):
    github = GitHub(gh_env.root)
    assert github.comment("pr", 7, "--not an option")[0]
    assert github.create_issue("Title", "")[0]
    assert _calls(gh_env) == [
        ["pr", "comment", "7", "--body", "--not an option"],
        ["issue", "create", "--title", "Title", "--body", ""],
    ]


def test_repositories_come_in_githubs_order(gh_env):
    lines = [
        {"full_name": "alice/b", "description": None, "private": True},
        {"full_name": "org/a", "description": "A tool", "private": False},
    ]
    _canned(gh_env, **{"user/repos": {"out": "\n".join(map(json.dumps, lines))}})
    found = GitHub(gh_env.root).repositories()
    assert [(r.name, r.description, r.private) for r in found] == [("alice/b", "", True), ("org/a", "A tool", False)]
