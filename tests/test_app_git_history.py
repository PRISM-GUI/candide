"""What a right click on a commit of the History tab does to the branch."""

import pytest

from git_help import commit, git, made, shown, write


@pytest.fixture
def repo(tmp_path):
    root = made(tmp_path / "work", a_txt="one\n")
    commit(root, "second", a_txt="two\n")
    git(root, "switch", "-c", "side", "HEAD~1")
    commit(root, "aside", s_txt="s\n")
    git(root, "switch", "main")
    return root


def _log(root):
    return git(root, "log", "--format=%s").split("\n")[:-1]


def _choose(window, app, subject, label):
    table = window.log_table
    app.wait_until(lambda: subject in [each.subject for each in table.commits], 10)

    def act():
        log = window._git.log
        log._chosen = next(each for each in table.commits if each.subject == subject)
        items = log._menu()
        assert label in items, items
        log._choose(label)

    window._post(act)


def test_a_commit_is_copied_and_undone(repo):
    with shown(repo) as (window, app):
        _choose(window, app, "aside", "Copy to main (cherry-pick)")
        app.wait_until(lambda: _log(repo) == ["aside", "second", "first"], 10)
        _choose(window, app, "second", "Undo with a new commit (revert)")
        app.wait_until(lambda: _log(repo)[0] == 'Revert "second"', 10)


def test_a_tag_is_named(repo):
    with shown(repo) as (window, app):
        _choose(window, app, "first", "Tag here…")
        app.wait_until(lambda: window.log_branch_popup.open, 10)
        assert window.log_branch_title.value.endswith(": first")
        window._post(lambda: window._git.log.name_given("v1"))
        app.wait_until(lambda: git(repo, "tag") == "v1\n", 10)
        app.wait_until(lambda: any(ref.name == "v1" for each in window.log_table.commits for ref in each.refs), 10)


def _reset(window, app, row):
    _choose(window, app, "first", "Reset main to this commit…")
    app.wait_until(lambda: window.quick_open.open, 10)
    window._post(lambda: window._quick.open_row(row))


def test_a_reset_that_keeps_the_changes_asks_nothing(repo):
    with shown(repo) as (window, app):
        _reset(window, app, 0)
        app.wait_until(lambda: _log(repo) == ["first"], 10)
        assert git(repo, "status", "--porcelain") == "M  a.txt\n"
        assert not window.discard_popup.open


def test_a_hard_reset_asks_twice_and_the_files_are_kept(repo):
    write(repo, a_txt="mine\n")
    with shown(repo) as (window, app):
        _reset(window, app, 2)
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert window.discard_text.value == (
            "1 commit leaves the branch, on no other branch. The changes to 1 file go: a.txt. "
            "What it was stays in its history."
        )
        window.discard_yes.value += 1
        app.wait_until(lambda: "Really reset main" in window.discard_text.value and window.discard_popup.open, 10)
        assert _log(repo) == ["second", "first"]
        window.discard_yes.value += 1
        app.wait_until(lambda: _log(repo) == ["first"], 10)
        assert (repo / "a.txt").read_text() == "one\n"
        kept = window.core.local_history.read(
            lambda history: [history.data(version.id)[1] for version in history.versions("a.txt")]
        ).result()
        assert b"mine\n" in kept


def test_a_hard_reset_can_be_refused_the_second_time(repo):
    with shown(repo) as (window, app):
        _reset(window, app, 2)
        app.wait_until(lambda: window.discard_popup.open, 10)
        window.discard_yes.value += 1
        app.wait_until(lambda: "Really reset" in window.discard_text.value and window.discard_popup.open, 10)
        window.discard_no.value += 1
        app.wait_until(lambda: not window.discard_popup.open, 10)
        assert _log(repo) == ["second", "first"]


def _pick(window, app, label):
    app.wait_until(lambda: window.quick_open.open and label in window._quick._labels, 10)
    window._post(lambda: window._quick.open_row(window._quick._labels.index(label)))


def test_a_tag_is_pushed_then_deleted_here_and_there(repo):
    git(repo.parent, "init", "--bare", "server.git")
    git(repo, "remote", "add", "origin", "../server.git")
    git(repo, "tag", "v1", "HEAD~1")
    server = repo.parent / "server.git"
    with shown(repo) as (window, app):
        _choose(window, app, "first", "Tag v1…")
        _pick(window, app, "Push v1")
        app.wait_until(lambda: git(server, "tag") == "v1\n", 10)
        _choose(window, app, "first", "Tag v1…")
        _pick(window, app, "Delete v1…")
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert window.discard_text.value.startswith("Delete the tag v1? No commit is lost")
        window.discard_yes.value += 1
        app.wait_until(lambda: window.discard_text.value.startswith("The server has the tag v1 too. Delete it there?"), 10)
        assert git(repo, "tag") == "" and git(server, "tag") == "v1\n"
        window.discard_yes.value += 1
        app.wait_until(lambda: git(server, "tag") == "", 10)


def test_the_branches_of_a_commit_offer_what_the_list_does(repo):
    with shown(repo) as (window, app):
        _choose(window, app, "aside", "Branch side…")
        app.wait_until(lambda: window.quick_open.open, 10)
        assert window._quick._labels == [
            "Check out side", "Merge side into main", "Rebase main onto side", "Rename side…", "Delete side…", "Copy its name",
        ]  # fmt: skip
        window._post(lambda: setattr(window.quick_open, "open", False))
        _choose(window, app, "second", "Branch main…")
        app.wait_until(lambda: window.quick_open.open and window._quick._labels[0] == "Rename main…", 10)
        assert window._quick._labels == ["Rename main…", "Copy its name"]
