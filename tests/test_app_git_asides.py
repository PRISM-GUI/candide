"""The Changes tab's "Set aside" section, and the offer to carry changes to another branch."""

import pytest

from git_help import choose, commit, git, made, rows, shown, write


@pytest.fixture
def repo(tmp_path):
    root = made(tmp_path / "work", a_txt="one\n", b_txt="b\n")
    git(root, "switch", "-c", "fix")
    commit(root, "the fix", b_txt="fixed\n")
    git(root, "switch", "main")
    return root


def _versions(window, path):
    return window.core.local_history.read(
        lambda history: [history.data(version.id)[1].decode() for version in history.versions(path)]
    ).result()


def _set_aside(window, app, name):
    window._post(lambda: window._git._more_choice("Set changes aside…"))
    app.wait_until(lambda: window.sa_popup.open, 10)
    window.sa_name.value = name
    window.sa_yes.value += 1
    app.wait_until(lambda: f"  {name}" in rows(window), 10)


def test_changes_are_set_aside_looked_at_and_taken_back(repo):
    write(repo, a_txt="mine\n", new_txt="new\n")
    with shown(repo) as (window, app):
        app.wait_until(lambda: "  ? new.txt" in rows(window), 10)
        _set_aside(window, app, "for later")
        assert not window.sa_popup.open and window.sa_new_there.value
        assert rows(window) == ["Set aside (1)", "  for later"]
        assert not (repo / "new.txt").exists()
        choose(window, "  for later", "Look")
        app.wait_until(lambda: any(key.startswith("diff:aside ") for key in window.open_files.to_list()), 10)
        key = next(key for key in window.open_files.to_list() if key.startswith("diff:aside "))
        assert "+mine" in window._git.diffs[key].text
        choose(window, "  for later", "Take back")
        app.wait_until(lambda: "  ? new.txt" in rows(window), 10)
        assert (repo / "a.txt").read_text() == "mine\n"


def test_dropping_asks_and_the_files_stay_in_the_local_history(repo):
    write(repo, a_txt="mine\n", new_txt="new\n")
    with shown(repo) as (window, app):
        app.wait_until(lambda: "  ? new.txt" in rows(window), 10)
        _set_aside(window, app, "for later")
        choose(window, "  for later", "Drop…")
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert window.discard_text.value == "Drop “for later”? Its files stay in their histories."
        assert "mine\n" in _versions(window, "a.txt") and "new\n" in _versions(window, "new.txt")
        window.discard_yes.value += 1
        app.wait_until(lambda: "  for later" not in rows(window), 10)
    assert git(repo, "stash", "list") == ""


def test_edits_that_are_not_saved_are_not_left_out(repo):
    with shown(repo) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: "a.txt" in window._documents, 10)
        window._post(lambda: window._documents["a.txt"].replace((0, 0), (0, 0), "x"))
        app.wait_until(lambda: "a.txt" in window._modified, 5)
        window._post(lambda: window._git._more_choice("Set changes aside…"))
        app.wait_until(lambda: window.status.value == "Save a.txt first", 5)
        assert not window.sa_popup.open


def test_a_checkout_refused_for_changes_offers_to_carry_them(repo):
    write(repo, a_txt="mine\n", b_txt="fixed\n")
    with shown(repo) as (window, app):
        window._post(lambda: window._git.branches.go("fix", "switch", "fix"))
        app.wait_until(lambda: window.of_there.value and "in the way of fix" in window.of_text.value, 10)
        assert window.of_yes.text == "Switch with them"
        window.of_yes.value += 1
        app.wait_until(lambda: window.git_branch.value == "fix", 10)
        assert (repo / "a.txt").read_text() == "mine\n"
    assert git(repo, "stash", "list") == ""


def test_the_offer_goes_with_the_next_checkout(repo):
    write(repo, b_txt="mine\n")
    with shown(repo) as (window, app):
        window._post(lambda: window._git.branches.go("fix", "switch", "fix"))
        app.wait_until(lambda: "in the way of fix" in window.of_text.value, 10)
        window._post(lambda: window._git.branches.go("idea", "branch", "idea", "HEAD"))
        app.wait_until(lambda: window.git_branch.value == "idea", 10)
        assert "in the way of" not in window.of_text.value or not window.of_there.value
