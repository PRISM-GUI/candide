import json
import subprocess

import pytest

from candide.plugins.git import Git
from candide.plugins.last_good import LastGood, Snapshot, changed_since, snapshot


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


def test_a_commit_git_no_longer_has_is_not_taken_for_no_change(repo):
    with pytest.raises(LookupError):
        changed_since(Git(repo), Snapshot("0" * 40))


def test_what_last_worked_is_there_the_next_time(tmp_path):
    good = LastGood(tmp_path)
    one, two = Snapshot("a" * 40, {"b.py": "1"}), Snapshot("b" * 40)
    good.keep([("build", "ninja"), ("test", "pytest a")], one)
    good.keep([("build", "ninja")], two)
    good.save()
    again = LastGood(tmp_path)
    assert (again.get(("build", "ninja")), again.get(("test", "pytest a")), again.get(("run", "x"))) == (two, one, None)
    LastGood(None).save()


@pytest.mark.parametrize("snapshots", [
    [["--output=/tmp/x", {}]], [["a" * 40, {"../../secret": "1"}]], [["a" * 40, {"/etc/passwd": "1"}]], [["a" * 40, ["b"]]],
    [["a" * 40]], "text", [[1, {}]], [["a" * 40, {"b": 1}]],
])
def test_a_file_a_cloned_project_shipped_names_nothing_outside(tmp_path, snapshots):
    (tmp_path / "last_good.json").write_text(json.dumps({"snapshots": snapshots, "good": [["build", "ninja", 0]]}))
    assert LastGood(tmp_path).get(("build", "ninja")) is None
