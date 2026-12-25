"""The branch list's right click, and a pull or a push when the branch and the server's went apart."""

import prism
import pytest

from candide.ui.quick_open_window import QuickOpenSide
from git_help import commit, configured, git, made, shown, without_settings


@pytest.fixture(autouse=True)
def no_settings(monkeypatch, tmp_path):
    without_settings(monkeypatch, tmp_path)


@pytest.fixture
def repo(tmp_path):
    """main and fix, each with a commit of its own; main is on a server."""
    root = made(tmp_path / "work", a_txt="one\n")
    git(tmp_path, "init", "--bare", "-b", "main", "server.git")
    git(root, "remote", "add", "origin", "../server.git")
    git(root, "push", "-u", "origin", "main")
    git(root, "switch", "-c", "fix")
    commit(root, "the fix", f_txt="f\n")
    git(root, "switch", "main")
    commit(root, "on main", m_txt="m\n")
    return root


def _log(root):
    return git(root, "log", "--format=%s").split("\n")[:-1]


def _menu_of(window, app, branch, item):
    """A right click on the branch's row, then `item`."""
    window._post(window._git.branches.pick)
    app.wait_until(lambda: window.quick_open.open and window._quick._menus, 10)

    def act():
        quick = window._quick
        window.quick_results.selected = next(i for i, label in enumerate(quick._labels) if label.startswith(branch))
        quick._right_clicked()

    window._post(act)
    app.wait_until(lambda: not window._quick._menus and item in window._quick._labels, 10)
    window._post(lambda: window._quick.open_row(window._quick._labels.index(item)))


def test_a_branch_is_merged_from_the_list(repo):
    with shown(repo) as (window, app):
        _menu_of(window, app, "fix", "Merge fix into main")
        app.wait_until(lambda: _log(repo)[0] == "Merge branch 'fix'", 10)
        assert not window.quick_open.open
        assert git(repo, "branch", "--show-current") == "main\n"


def test_a_rebase_of_what_the_server_has_is_asked_about(repo):
    git(repo, "push")
    with shown(repo) as (window, app):
        _menu_of(window, app, "fix", "Rebase main onto fix")
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert window.discard_text.value.startswith("A commit of main the server has already.")
        window.discard_yes.value += 1
        app.wait_until(lambda: _log(repo) == ["on main", "the fix", "first"], 10)


def test_a_right_click_does_not_choose_the_row():
    chosen, posted = [], []

    class Window(prism.Model):
        quick_open = prism.popup()
        quick_query = prism.text_field("")
        quick_results = prism.list_field([])
        quick_menu = prism.context_menu([])
        quick_hint = prism.label("")

        def _post(self, call):
            posted.append(call)

        def view(self, vb):
            quick.build(vb)

    window = Window()
    quick = QuickOpenSide(window)
    rows = [("main", lambda: chosen.append("main")), ("fix", lambda: chosen.append("fix"))]
    menu = [("Merge", lambda: chosen.append("merged"))]
    quick.choose(rows, menus={"fix": menu})

    def run_posted():
        while posted:
            posted.pop(0)()

    try:
        prism._click(window, "fix", right=True)
        run_posted()
        assert chosen == [] and window.quick_results.to_list() == ["Merge"]
        prism._click(window, "Merge")
        run_posted()
        assert chosen == ["merged"]
        quick.choose(rows, menus={"fix": menu})
        prism._click(window, "fix")
        run_posted()
        assert chosen == ["merged", "fix"]
    finally:
        quick.close()


def _apart(repo):
    other = repo.parent / "other"
    git(repo.parent, "clone", "server.git", "other")
    configured(other)
    commit(other, "from the other", o_txt="o\n")
    git(other, "push")


def test_a_pull_offers_merge_or_rebase_and_remembers(repo):
    _apart(repo)
    with shown(repo) as (window, app):
        window.git_pull.value += 1
        app.wait_until(lambda: window.quick_open.open, 10)
        assert "went apart" in window.status.value
        assert [label for label, _act in window._quick.choices] == [
            "Merge: one more commit joins both",
            "Rebase: your commit comes after those of origin/main",
            "Merge, and always in this project",
            "Rebase, and always in this project",
        ]
        window._post(lambda: window._quick.open_row(3))
        app.wait_until(lambda: _log(repo) == ["on main", "from the other", "first"], 10)
        app.wait_until(lambda: window.git_more.items[0] == "Take back: a pull", 10)
        window._post(lambda: window._git._more_choice("Take back: a pull"))
        app.wait_until(lambda: window.status.value == "Taken back: a pull. The next pull brings it again", 10)
        assert _log(repo) == ["on main", "first"] and not (repo / "o.txt").exists()
    assert git(repo, "config", "--local", "pull.rebase") == "true\n"


def test_a_push_after_an_amend_asks_to_replace(repo):
    git(repo, "push")
    git(repo, "commit", "--amend", "-m", "on main, better")
    with shown(repo) as (window, app):
        window.git_push.value += 1
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert "origin/main still has a commit that you amended" in window.discard_text.value
        window.discard_yes.value += 1
        app.wait_until(lambda: git(repo, "log", "-1", "--format=%s", "origin/main") == "on main, better\n", 10)


def test_a_push_that_the_server_refuses_says_what_to_do(repo):
    _apart(repo)
    with shown(repo) as (window, app):
        window.git_push.value += 1
        app.wait_until(lambda: window.status.value == "The server has commits that are not here: pull first", 10)


def _yes(window, app, starts):
    """Clicks on the question's button, once it is the one that starts so."""
    app.wait_until(lambda: window.discard_popup.open and window.discard_text.value.startswith(starts), 10)
    text, button = window.discard_text.value, window.discard_yes.text
    window.discard_yes.value += 1
    return text, button


def _heads(root):
    return git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


def test_a_branch_with_commits_of_its_own_is_deleted_when_the_user_says_so(repo):
    with shown(repo) as (window, app):
        _menu_of(window, app, "fix", "Delete fix…")
        text, button = _yes(window, app, "Delete the branch fix?")
        assert "Its commit “the fix” is nowhere else" in text and button == "Lose them"
        app.wait_until(lambda: _heads(repo) == ["main"], 10)
        app.wait_until(lambda: "It was at" in window.status.value, 10)
        assert not window.discard_popup.open
        assert window.git_more.items[0] == "Take back: branch fix deleted"
        window._post(lambda: window._git._more_choice("Take back: branch fix deleted"))
        app.wait_until(lambda: _heads(repo) == ["fix", "main"], 10)
        app.wait_until(lambda: window.status.value == "Taken back: branch fix deleted" and "Take back" not in window.git_more.items[0], 10)


def test_a_branch_is_deleted_here_then_on_the_server_after_a_question_of_its_own(repo):
    git(repo, "push", "-u", "origin", "fix")
    server = repo.parent / "server.git"
    with shown(repo) as (window, app):
        _menu_of(window, app, "fix", "Delete fix…")
        text, button = _yes(window, app, "Delete the branch fix?")
        assert "No commit is lost" in text and button == "Delete"
        app.wait_until(lambda: window.discard_text.value.startswith("The server has fix too. Delete it there?"), 10)
        assert _heads(repo) == ["main"] and _heads(server) == ["fix", "main"]
        assert "Its commit “the fix” is nowhere else" in window.discard_text.value
        window.discard_yes.value += 1
        app.wait_until(lambda: _heads(server) == ["main"], 10)


def test_the_servers_main_branch_stays(repo):
    git(repo, "switch", "fix")
    git(repo, "branch", "-m", "main", "old")
    with shown(repo) as (window, app):
        _menu_of(window, app, "origin/main", "Delete origin/main on the server…")
        app.wait_until(lambda: window.status.value == "main is the server's main branch: it stays", 10)
        assert not window.discard_popup.open


def test_a_branch_is_renamed_from_the_list(repo):
    with shown(repo) as (window, app):
        _menu_of(window, app, "fix", "Rename fix…")
        app.wait_until(lambda: window.log_branch_popup.open, 10)
        assert window.log_branch_name.value == "fix"
        window._post(lambda: window._git.log.name_given("better"))
        app.wait_until(lambda: _heads(repo) == ["better", "main"], 10)


def test_every_tag_is_pushed_from_the_menu(repo):
    for name in ("v1", "v2"):
        git(repo, "tag", name)
    with shown(repo) as (window, app):
        window._post(lambda: window._git._more_choice("Push all tags…"))
        _yes(window, app, "The server does not have 2 tags v")
        app.wait_until(lambda: git(repo.parent / "server.git", "tag").split() == ["v1", "v2"], 10)
        window._post(lambda: window._git._more_choice("Push all tags…"))
        app.wait_until(lambda: window.status.value == "The server has every tag already", 10)
