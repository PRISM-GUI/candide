"""What git is in the middle of, on real repositories: a merge, a rebase, a commit copied or taken back."""

import json
import os

import pytest

from candide.core import notebook as nb
from candide.core.conflicts import FIRST, SECOND
from candide.plugins.git import Git
from candide.plugins.git_ongoing import GitOngoing, set_aside, why
from git_help import commit, git, made, notebook


@pytest.fixture
def repo(tmp_path):
    """main and fix changed the same line; fix has two commits."""
    made(tmp_path, a_txt="a\nb\nc\n", gone_txt="here\n")
    git(tmp_path, "switch", "-c", "fix")
    commit(tmp_path, "fix one", a_txt="a\nfix\nc\n")
    commit(tmp_path, "fix two", b_txt="new\n")
    git(tmp_path, "switch", "main")
    commit(tmp_path, "main one", a_txt="a\nmain\nc\n")
    return tmp_path


def _now(root):
    status = Git(root).status()
    return GitOngoing(Git(root)).now(status.branch, status.upstream)


def _side(root, which):
    """The text of the first or the second side of a.txt's conflict."""
    lines = (root / "a.txt").read_text().split("\n")
    return lines[lines.index("=======") + (-1 if which == FIRST else 1)]


def test_nothing(repo):
    assert _now(repo) is None


def test_a_merge(repo):
    git(repo, "merge", "fix", check=False)
    now = _now(repo)
    assert (now.said, now.can_skip) == ("Merging fix into main", False)
    assert now.sides == ("yours (main)", "theirs (fix)")
    assert (_side(repo, FIRST), _side(repo, SECOND)) == ("main", "fix")


def test_in_a_rebase_yours_is_the_second_side(repo):
    git(repo, "switch", "fix")
    git(repo, "rebase", "main", check=False)
    now = _now(repo)
    assert (now.said, now.can_skip) == ("Rebasing fix onto main, 1 of 2", True)
    assert now.sides == ("theirs (main)", "yours (fix)")
    assert (_side(repo, FIRST), _side(repo, SECOND)) == ("main", "fix")


def test_a_rebase_by_patches(repo):
    git(repo, "switch", "fix")
    git(repo, "rebase", "--apply", "main", check=False)
    assert _now(repo).said == "Rebasing fix onto main, 1 of 2"


def test_commits_copied_and_taken_back(repo):
    one = git(repo, "rev-parse", "fix~1").strip()
    git(repo, "cherry-pick", "fix~1", check=False)
    assert _now(repo).said == f"Copying commit {one[:7]} to main"
    git(repo, "cherry-pick", "--abort")
    first = git(repo, "rev-parse", "HEAD").strip()
    commit(repo, "again", a_txt="a\nagain\nc\n")
    git(repo, "revert", "--no-edit", first, check=False)
    now = _now(repo)
    assert now.said == f"Taking commit {first[:7]} back from main"
    assert now.sides[1] == f"the one without {first[:7]}"


def test_in_a_worktree_of_its_own(repo, tmp_path_factory):
    other = tmp_path_factory.mktemp("other") / "tree"
    git(repo, "worktree", "add", str(other), "fix")
    git(other, "merge", "main", check=False)
    assert _now(other).said == "Merging main into fix"
    assert _now(repo) is None


def test_a_rebase_goes_on_to_its_end_without_an_editor(repo, monkeypatch):
    monkeypatch.setenv("GIT_EDITOR", "false")
    git(repo, "switch", "fix")
    git(repo, "rebase", "main", check=False)
    ongoing = GitOngoing(Git(repo))
    now = _now(repo)
    assert ongoing.solved("a.txt") == (False, "a.txt still has conflicts")
    (repo / "a.txt").write_text("a\nboth\nc\n")
    assert ongoing.solved("a.txt")[0]
    ok, said = ongoing.go_on(now)
    assert ok, said
    assert _now(repo) is None
    assert git(repo, "log", "--format=%s").split("\n")[:3] == ["fix two", "fix one", "main one"]


def test_the_next_commit_may_have_conflicts_too(repo):
    git(repo, "switch", "fix")
    commit(repo, "fix three", a_txt="a\nthird\nc\n")
    git(repo, "rebase", "main", check=False)
    ongoing = GitOngoing(Git(repo))
    (repo / "a.txt").write_text("a\nboth\nc\n")
    ongoing.solved("a.txt")
    ok, said = ongoing.go_on(_now(repo))
    assert (ok, said) == (False, "There are conflicts: they are in the Changes tab")
    assert _now(repo).step == 3


def test_skip_and_abort(repo):
    git(repo, "switch", "fix")
    before = git(repo, "rev-parse", "HEAD")
    ongoing = GitOngoing(Git(repo))
    git(repo, "rebase", "main", check=False)
    assert ongoing.abort(_now(repo))[0]
    assert (git(repo, "rev-parse", "HEAD"), _now(repo)) == (before, None)
    git(repo, "rebase", "main", check=False)
    assert ongoing.skip(_now(repo))[0]
    assert git(repo, "log", "--format=%s").split("\n")[:2] == ["fix two", "main one"]


def test_a_merge_with_its_own_message(repo):
    git(repo, "merge", "fix", check=False)
    ongoing = GitOngoing(Git(repo))
    assert ongoing.take("a.txt", SECOND)[0]
    assert (repo / "a.txt").read_text() == "a\nfix\nc\n"
    assert ongoing.go_on(_now(repo))[0]
    assert git(repo, "log", "-1", "--format=%B").strip() == "Merge branch 'fix'"


@pytest.mark.parametrize("which, there", [(FIRST, False), (SECOND, True)])
def test_a_file_that_one_side_deleted(repo, which, there):
    git(repo, "switch", "fix")
    commit(repo, "changed", gone_txt="changed\n")
    git(repo, "switch", "main")
    git(repo, "rm", "gone.txt")
    git(repo, "commit", "-m", "deleted")
    git(repo, "merge", "fix", check=False)
    (change,) = [each for each in Git(repo).status().files if each.path == "gone.txt"]
    assert why(change, _now(repo).sides) == "deleted in yours (main)"
    assert GitOngoing(Git(repo)).take("gone.txt", which)[0]
    assert (repo / "gone.txt").exists() is there
    assert "gone.txt" not in git(repo, "ls-files", "-u")


def test_what_was_set_aside_meets_other_changes():
    assert set_aside("main").sides == ("yours (main)", "what was set aside")


@pytest.mark.parametrize(
    "name",
    [pytest.param("*", marks=pytest.mark.skipif(os.name == "nt", reason="no file on Windows is named *")), "[ab].txt"],
)
@pytest.mark.parametrize("which", [FIRST, SECOND])
def test_a_file_named_like_a_pattern_is_only_itself(tmp_path, name, which):
    """One side deleted it: taking that side deletes this file and no other."""
    others = {"a_txt": "a\n", "b_txt": "b\n", "c_md": "c\n"}
    made(tmp_path, **others)
    (tmp_path / name).write_text("old\n")
    commit(tmp_path, "the odd name")
    git(tmp_path, "switch", "-c", "fix")
    (tmp_path / name).write_text("new\n")
    commit(tmp_path, "changed")
    git(tmp_path, "switch", "main")
    (tmp_path / name).unlink()
    commit(tmp_path, "deleted")
    git(tmp_path, "merge", "fix", check=False)
    (tmp_path / "a.txt").write_text("not staged\n")
    ongoing = GitOngoing(Git(tmp_path))

    ok, said = ongoing.take(name, which)

    assert ok, said
    assert (tmp_path / name).exists() is (which == SECOND)
    assert (tmp_path / "a.txt").read_text() == "not staged\n"
    assert git(tmp_path, "ls-files").split() == sorted(["a.txt", "b.txt", "c.md", *([name] if which == SECOND else [])])
    assert git(tmp_path, "diff", "--name-only").split() == ["a.txt"]


def _notebook_conflict(root, base, mine, theirs):
    made(root, a_ipynb=base)
    git(root, "switch", "-c", "fix")
    commit(root, "theirs", a_ipynb=theirs)
    git(root, "switch", "main")
    commit(root, "mine", a_ipynb=mine)
    git(root, "merge", "fix", check=False)
    return GitOngoing(Git(root))


def _cells(root):
    return [nb.source_of(cell) for cell in nb.read((root / "a.ipynb").read_bytes()).cells]


def test_a_notebook_run_on_both_sides_merges_by_cells(tmp_path):
    ongoing = _notebook_conflict(tmp_path, notebook("a", "b"), notebook("a2", "b", ran=1), notebook("a", "b", "c", ran=2))
    with pytest.raises(nb.NotANotebook):
        _cells(tmp_path)
    ok, said = ongoing.merge_cells("a.ipynb", ("yours", "theirs"))
    assert ok and "nothing is left to choose" in said and _cells(tmp_path) == ["a2", "b", "c"]
    assert ongoing.solved("a.ipynb")[0] and git(tmp_path, "ls-files", "-u") == ""


def test_a_cell_both_changed_keeps_the_conflict_and_is_not_solved_with_it(tmp_path):
    ongoing = _notebook_conflict(tmp_path, notebook("x = 1", "b", "é"), notebook("x = 2", "b2", "é"), notebook("x = 3\ny = 1", "b", ran=2))
    ok, said = ongoing.merge_cells("a.ipynb", ("yours (main)", "theirs (fix)"))
    assert ok and said == "a.ipynb: 1 cell that both sides changed has the two texts in it"
    assert _cells(tmp_path) == ["<<<<<<< yours (main)\nx = 2\n=======\nx = 3\ny = 1\n>>>>>>> theirs (fix)", "b2"]
    assert ongoing.solved("a.ipynb") == (False, "a.ipynb still has conflicts")
    book = nb.read((tmp_path / "a.ipynb").read_bytes())
    nb.set_source(book.cells[0], "x = 3")
    (tmp_path / "a.ipynb").write_bytes(nb.write(book))
    assert ongoing.solved("a.ipynb")[0]


def test_what_both_sides_changed_beside_the_cells_is_told(tmp_path):
    kernels = [json.dumps(json.loads(notebook("a")) | {"metadata": {"kernelspec": {"name": name, "display_name": name}}}) for name in ("python3", "own", "lab")]
    ok, said = _notebook_conflict(tmp_path, *kernels).merge_cells("a.ipynb", ("yours", "theirs"))
    assert ok and said.endswith(". Both changed more than text: the notebook says what was kept")


def test_a_cell_moved_here_and_changed_there_says_it_was_moved(tmp_path):
    moved = json.loads(notebook("a", "b", "c"))
    moved["cells"].append(moved["cells"].pop(0))
    ongoing = _notebook_conflict(tmp_path, notebook("a", "b", "c"), json.dumps(moved, indent=1) + "\n", notebook("a2", "b", "c"))
    ok, said = ongoing.merge_cells("a.ipynb", ("yours", "theirs"))
    assert ok and said.endswith("once you have looked at it. 1 cell was moved: it is at its new place") and _cells(tmp_path) == ["b", "c", "a2"]


def test_a_cell_deleted_here_and_changed_there(tmp_path):
    ongoing = _notebook_conflict(tmp_path, notebook("a", "x = 1\ny = 2"), notebook("a"), notebook("a", "x = 1\ny = 3"))
    assert ongoing.merge_cells("a.ipynb", ("yours", "theirs"))[0]
    assert _cells(tmp_path) == ["a", "<<<<<<< yours\n=======\nx = 1\ny = 3\n>>>>>>> theirs"]


def test_a_notebook_that_cannot_be_merged_by_cells_stays(tmp_path):
    ongoing = _notebook_conflict(tmp_path, notebook("a"), notebook("b"), "no notebook\n")
    was = (tmp_path / "a.ipynb").read_bytes()
    ok, said = ongoing.merge_cells("a.ipynb", ("yours", "theirs"))
    assert not ok and said.startswith("a.ipynb cannot be merged by cells: it is not JSON") and (tmp_path / "a.ipynb").read_bytes() == was
