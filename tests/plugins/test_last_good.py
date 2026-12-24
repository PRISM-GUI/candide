import subprocess

import pytest

from candide.plugins.git import Git
from candide.plugins.last_good import changed_since, snapshot


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "config", "user.name", "Ada")
    git(tmp_path, "config", "user.email", "ada@example.com")
    for name in "abc":
        (tmp_path / name).write_text("1\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "first")
    return tmp_path


def test_what_was_already_modified_then_is_not_a_change(repo):
    (repo / "a").write_text("2\n")
    then = snapshot(Git(repo))
    assert changed_since(Git(repo), then) == []
    (repo / "b").write_text("2\n")
    (repo / "new é").write_text("2\n")
    (repo / "c").unlink()
    assert changed_since(Git(repo), then) == ["b", "c", "new é"]


def test_a_commit_is_a_change_only_for_what_it_added_since(repo):
    (repo / "a").write_text("2\n")
    then = snapshot(Git(repo))
    git(repo, "commit", "-am", "a, as it was then")
    assert changed_since(Git(repo), then) == []
    (repo / "b").write_text("2\n")
    git(repo, "commit", "-am", "b")
    assert changed_since(Git(repo), then) == ["b"]


def test_a_change_undone_since_counts(repo):
    (repo / "a").write_text("2\n")
    then = snapshot(Git(repo))
    git(repo, "checkout", "a")
    assert changed_since(Git(repo), then) == ["a"]


def test_paths_are_those_of_the_project_inside_its_repository(repo):
    (repo / "in").mkdir()
    (repo / "in" / "d").write_text("1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "in")
    then = snapshot(Git(repo / "in"))
    (repo / "in" / "d").write_text("2\n")
    (repo / "a").write_text("2\n")
    assert changed_since(Git(repo / "in"), then) == ["d"]


def test_nothing_is_known_before_the_first_commit(tmp_path):
    git(tmp_path, "init")
    assert snapshot(Git(tmp_path)) is None
