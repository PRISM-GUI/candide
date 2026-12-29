"""The history as git tells it."""

import os
import subprocess

import pytest

from candide.core.core import open_workspace
from candide.plugins.git import Git
from candide.plugins.git_log import ChangedPath, GitLog, GitLogCommands, Ref, Scope, parse_name_status, parse_refs
from candide.ui.kept_rows import day


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """main: first, second, then the merge of `side`, which renamed a.py; tag v1 on the first."""
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "config", "user.name", "Ada")
    git(tmp_path, "config", "user.email", "ada@example.com")
    (tmp_path / "a.py").write_text("x = 1\ny = 2\nz = 3\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "first\n\nWhy it is.")
    git(tmp_path, "tag", "v1")
    git(tmp_path, "switch", "-c", "side")
    git(tmp_path, "mv", "a.py", "b.py")
    git(tmp_path, "commit", "-m", "renamed")
    git(tmp_path, "switch", "main")
    (tmp_path / "c.py").write_text("")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "second")
    git(tmp_path, "merge", "side", "-m", "merged")
    return tmp_path


def test_refs_have_a_name_and_a_kind():
    raw = "HEAD -> refs/heads/main, tag: refs/tags/v1, refs/remotes/origin/main, refs/remotes/origin/HEAD, refs/stash"
    assert parse_refs(raw) == (Ref("main", "head"), Ref("v1", "tag"), Ref("origin/main", "remote"))
    assert parse_refs("HEAD") == (Ref("HEAD", "head"),) and parse_refs("") == ()


def test_a_rename_has_its_old_path():
    assert parse_name_status("M\0a b.py\0R090\0old\0new\0") == (ChangedPath("M", "a b.py"), ChangedPath("R", "new", "old"))


def test_the_log_has_every_branch_newest_first_and_comes_by_pages(repo):
    log = GitLog(Git(repo))
    every = log.page(0, 100)
    assert every[0].subject == "merged" and len(every[0].parents) == 2
    assert {commit.subject for commit in every} == {"merged", "second", "renamed", "first"}
    assert every[0].refs == (Ref("main", "head"),) and every[-1].refs == (Ref("v1", "tag"),)
    assert log.page(0, 2) + log.page(2, 2) == every and log.page(4, 2) == []


def test_a_files_history_goes_through_its_renames(repo):
    assert [commit.subject for commit in GitLog(Git(repo)).page(0, 10, Scope("b.py"))] == ["renamed", "first"]


def test_a_commits_details_are_its_message_and_files_a_merges_what_it_brought(repo):
    log = GitLog(Git(repo))
    merge, first = log.page(0, 10)[0], log.page(0, 10)[-1]
    assert log.details(merge.sha).files == (ChangedPath("R", "b.py", "a.py"),)
    details = log.details(first.sha)
    assert "Ada <ada@example.com>" in details.text and "Why it is." in details.text
    assert "+x = 1" in log.file_diff(first.sha, details.files[0])


def test_a_file_named_like_an_option_is_only_a_file(repo):
    (repo / "--all").write_text("1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "odd name")
    assert [commit.subject for commit in GitLog(Git(repo)).page(0, 10, Scope("--all"))] == ["odd name"]


@pytest.mark.skipif(os.name == "nt", reason="no file on Windows is named [b]*.py")
def test_a_file_named_like_a_pattern_is_only_a_file(repo):
    (repo / "[b]*.py").write_text("2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "odd names")
    log = GitLog(Git(repo))
    assert [commit.subject for commit in log.page(0, 10, Scope("[b]*.py", (1, 1), "2\n"))] == ["odd names"]
    sha = log.page(0, 1)[0].sha
    assert "b.py" not in log.file_diff(sha, ChangedPath("A", "[b]*.py")).replace("[b]*.py", "")


def test_heads_change_with_a_branch_a_checkout_and_a_commit(repo):
    log = GitLog(Git(repo))
    seen = [log.heads()]
    for command in (["branch", "other"], ["switch", "side"], ["commit", "--allow-empty", "-m", "more"]):
        git(repo, *command)
        seen.append(log.heads())
    assert len(set(seen)) == 4


def test_a_branch_is_made_and_checked_out_and_a_bad_name_is_refused(repo):
    log = GitLog(Git(repo))
    first = log.page(0, 10)[-1]
    assert log.branch("again", first.sha)[0] and Git(repo).status().branch == "again"
    for bad in ("-f", "a b", ""):
        assert not log.branch(bad, first.sha)[0]
    assert log.switch("main")[0] and log.detach(first.sha)[0]
    with pytest.raises(ValueError):
        log.switch("--discard-changes")


def test_no_commit_yet_is_an_empty_log(tmp_path):
    git(tmp_path, "init")
    assert GitLog(Git(tmp_path)).page(0, 10) == []


def test_a_name_with_control_characters_and_an_absurd_date_are_only_shown(repo):
    env = {"GIT_AUTHOR_NAME": "Eve\x1f0\x1fx", "GIT_AUTHOR_EMAIL": "e@e", "GIT_AUTHOR_DATE": "@99999999999999 +0000"}
    subprocess.run(["git", "commit", "--allow-empty", "-m", "odd\x1fone"], cwd=repo, check=True, capture_output=True, env={**os.environ, **env})
    [newest] = GitLog(Git(repo)).page(0, 1)
    assert (newest.author, newest.subject, newest.refs) == ("Eve\x1f0\x1fx", "odd\x1fone", (Ref("main", "head"),))
    assert day(newest.time) == ""
    assert len(GitLog(Git(repo)).page(0, 10)) == 5


def test_an_incoming_commit_with_control_characters_in_its_name_is_read(repo):
    git(repo, "branch", "ahead")
    git(repo, "branch", "-u", "ahead")
    git(repo, "switch", "ahead")
    env = {"GIT_AUTHOR_NAME": "Eve\x1f0\x1fx", "GIT_AUTHOR_EMAIL": "e@e"}
    subprocess.run(["git", "commit", "--allow-empty", "-m", "odd"], cwd=repo, check=True, capture_output=True, env={**os.environ, **env})
    git(repo, "switch", "main")
    [commit] = Git(repo).incoming()
    assert (commit.author, commit.subject) == ("Eve\x1f0\x1fx", "odd")


def test_branches_come_with_those_only_the_server_has(repo, tmp_path_factory):
    clone = tmp_path_factory.mktemp("clones") / "copy"
    git(repo, "branch", "team/fix")
    git(repo, "clone", str(repo), str(clone))
    log = GitLog(Git(clone))
    assert {(b.name, b.current, b.remote) for b in log.branches()} == {
        ("main", True, False), ("origin/side", False, True), ("origin/team/fix", False, True),
    }
    assert log.track(next(branch for branch in log.branches() if branch.name == "origin/team/fix"))[0]
    assert [b.name for b in log.branches()][:2] in (["main", "team/fix"], ["team/fix", "main"])
    assert "origin/team/fix" not in {b.name for b in log.branches()}


def test_a_switch_that_would_lose_changes_names_the_files(repo):
    git(repo, "switch", "-c", "other")
    (repo / "c.py").write_text("other\n")
    git(repo, "commit", "-am", "c changed")
    git(repo, "switch", "main")
    (repo / "c.py").write_text("mine\n")
    assert GitLog(Git(repo)).switch("other") == (False, "Commit your changes, discard them or set them aside first: c.py")
    assert (repo / "c.py").read_text() == "mine\n"


def test_the_history_of_lines_as_they_are_now(repo):
    """b.py was a.py; the file on disk has a new line above the one asked about."""
    log = GitLog(Git(repo))
    (repo / "b.py").write_text("x = 1\ny = 20\nz = 3\n")
    git(repo, "commit", "-am", "twenty")
    now = "new\nx = 1\ny = 20\nz = 3\n"

    def subjects(first, last):
        return [commit.subject for commit in log.page(0, 10, Scope("b.py", (first, last), now))]

    assert subjects(3, 3) == ["twenty", "first"] and subjects(4, 4) == ["first"]
    assert subjects(1, 1) == []  # not committed yet
    assert [commit.subject for commit in log.page(1, 10, Scope("b.py", (3, 3), now))] == ["first"]


def test_the_history_of_lines_from_a_folder_inside_the_repository(repo):
    (repo / "in").mkdir()
    (repo / "in" / "d.py").write_text("one\ntwo\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "inside")
    log = GitLog(Git(repo / "in"))
    assert [commit.subject for commit in log.page(0, 10, Scope("d.py", (2, 2), "one\ntwo\n"))] == ["inside"]


def test_two_commits_and_the_files_now_are_compared(repo):
    log = GitLog(Git(repo))
    old, new = log.page(0, 10)[-1].sha, log.page(0, 10)[0].sha
    assert "rename to b.py" in log.compare(old, new) and "c.py" in log.compare(old, new)
    (repo / "b.py").write_text("changed\n")
    assert "+changed" in log.compare(new)
    git(repo, "checkout", "b.py")
    assert log.compare(new) == "No difference\n"
    with pytest.raises(ValueError, match="revision"):
        log.compare("--output=x")


def test_the_history_up_to_a_moment_and_when_each_commit_was_made(repo):
    for date in ("2020-01-05", "2020-03-05"):
        env = {**os.environ, "GIT_COMMITTER_DATE": f"{date}T12:00:00", "GIT_AUTHOR_DATE": f"{date}T12:00:00"}
        subprocess.run(["git", "commit", "--allow-empty", "-m", date], cwd=repo, check=True, capture_output=True, env=env)
    log = GitLog(Git(repo))
    times = [commit.time for commit in log.made()]
    assert len(times) == 6 and sorted(times)[1] - sorted(times)[0] == pytest.approx(60 * 86400, abs=7200)
    until = sorted(times)[0] + 1
    assert [commit.subject for commit in log.page(0, 10, Scope(until=until))] == ["2020-01-05"]
    assert len(log.made(Scope("b.py", until=until))) == 2  # the whole time of the file


def test_no_commit_has_no_time(tmp_path):
    git(tmp_path, "init")
    assert GitLog(Git(tmp_path)).made() == []


def test_who_changed_some_lines_and_how_often(repo):
    text = "x = 1\ny = 5\nz = 3\n"
    (repo / "b.py").write_text(text)
    git(repo, "-c", "user.name=Bob B", "commit", "-am", "y")
    core = open_workspace(repo)
    commands = GitLogCommands(core, GitLog(Git(repo)))
    (repo / "b.py").write_text("new\n" + text)  # the lines as they are now, one lower than in the last commit
    lines = commands.churn("b.py", 3, 3)
    assert lines["commits"] == 2 and {each["name"]: each["commits"] for each in lines["authors"]} == {"Bob B": 1, "Ada": 1}
    assert lines["first"] <= lines["last"] and len(lines["last"]) == 10
    assert commands.churn("b.py", 4, 4)["commits"] == 1
    assert commands.churn("b.py")["commits"] == 3  # with its rename
    assert commands.churn("b.py", 1, 1) == {"commits": 0, "first": "", "last": "", "authors": []}
    with pytest.raises(ValueError):
        commands.churn("../b.py", 1, 1)
    core.close()
