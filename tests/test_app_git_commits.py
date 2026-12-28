"""The Changes tab's "…" menu: the last commit amended or undone."""

import pytest

from git_help import commit, git, made, rows, shown, write


@pytest.fixture
def repo(tmp_path):
    root = made(tmp_path / "work", a_txt="one\n")
    commit(root, "second\n\nits body", a_txt="one\ntwo\n")
    return root


def _push(root):
    git(root.parent, "init", "--bare", "-b", "main", "server.git")
    git(root, "remote", "add", "origin", "../server.git")
    git(root, "push", "-u", "origin", "main")



def test_amend_shows_the_last_message_and_gives_the_typed_one_back(repo):
    write(repo, a_txt="one\ntwo\nthree\n")
    git(repo, "add", "-A")
    with shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit (1 staged)", 10)
        window.git_message.value = "for later"
        window._post(lambda: window._git._more_choice("Amend the last commit"))
        app.wait_until(lambda: window.git_commit.text == "Amend (1 staged)", 10)
        assert window.git_message.value == "second\n\nits body"
        assert "Do not amend" in window.git_more.items
        window.git_message.value = "second, better\n\nits body"
        window.git_commit.value += 1
        app.wait_until(lambda: window.git_commit.text == "Commit", 10)
        assert window.git_message.value == "for later"
    assert git(repo, "log", "-1", "--format=%B").strip() == "second, better\n\nits body"
    assert git(repo, "show", "HEAD:a.txt") == "one\ntwo\nthree\n"
    assert git(repo, "rev-list", "--count", "HEAD").strip() == "2"


def test_amend_can_be_left(repo):
    with shown(repo) as (window, app):
        window._post(lambda: window._git._more_choice("Amend the last commit"))
        app.wait_until(lambda: window.git_commit.text == "Amend", 10)
        window._post(lambda: window._git._more_choice("Do not amend"))
        app.wait_until(lambda: window.git_commit.text == "Commit" and window.git_message.value == "", 10)


def test_a_pushed_commit_is_asked_about_once(repo):
    _push(repo)
    with shown(repo) as (window, app):
        window._post(lambda: window._git._more_choice("Amend the last commit"))
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert "“second” is already on the server" in window.discard_text.value
        assert window.git_commit.text == "Commit"
        window.discard_yes.value += 1
        app.wait_until(lambda: window.git_commit.text == "Amend", 10)
        assert not window.discard_popup.open


def test_undo_stages_what_the_last_commit_changed_and_keeps_its_message(repo):
    with shown(repo) as (window, app):
        window._post(lambda: window._git._more_choice("Undo the last commit"))
        app.wait_until(lambda: "Staged (1)" in rows(window), 10)
        assert window.git_message.value == "second\n\nits body"
        assert git(repo, "log", "--format=%s") == "first\n"


def test_undo_of_a_pushed_commit_can_be_refused(repo):
    _push(repo)
    with shown(repo) as (window, app):
        window._post(lambda: window._git._more_choice("Undo the last commit"))
        app.wait_until(lambda: window.discard_popup.open, 10)
        window.discard_no.value += 1
        app.wait_until(lambda: not window.discard_popup.open, 10)
    assert git(repo, "log", "--format=%s") == "second\nfirst\n"


def test_a_commit_asks_about_a_staged_file_that_is_not_saved(repo):
    write(repo, a_txt="one\ntwo\nthree\n")
    git(repo, "add", "-A")
    with shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit (1 staged)", 10)
        window.open_file("a.txt")
        app.wait_until(lambda: window.current_path == "a.txt", 10)
        window._documents["a.txt"].replace((0, 0), (0, 0), "zero ")
        app.wait_until(lambda: window.unsaved_files() == ["a.txt"], 10)
        window.git_message.value = "third"
        window.git_commit.value += 1
        app.wait_until(lambda: window.discard_popup.open, 10)
        assert window.discard_text.value.startswith("Not saved: a.txt.")
        window._post(window._git._said_yes)
        app.wait_until(lambda: window.git_commit.text == "Commit", 10)
    assert git(repo, "show", "HEAD:a.txt") == "one\ntwo\nthree\n"


def test_with_nothing_staged_the_button_commits_every_change_and_says_so(repo):
    write(repo, a_txt="one\ntwo\nthree\n", new_txt="new\n")
    with shown(repo) as (window, app):
        app.wait_until(lambda: window.git_commit.text == "Commit all (2)", 10)
        window.git_message.value = "third"
        window.git_commit.value += 1
        app.wait_until(lambda: window.git_commit.text == "Commit", 10)
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "log", "-1", "--format=%s").strip() == "third"
    assert git(repo, "show", "HEAD:new.txt") == "new\n"


def test_an_agent_writes_the_message_in_the_box(repo, monkeypatch):
    write(repo, a_txt="one\ntwo\nthree\n")
    given = []
    with shown(repo) as (window, app):
        ask = "Ask an agent for the message…"
        app.wait_until(lambda: ask in window.git_more.items, 10)
        monkeypatch.setattr(window._agents, "start_for", lambda task, *args, **more: given.append(task.prompt))
        window._post(lambda: window._git._more_choice(ask))
        app.wait_until(lambda: given, 10)
        assert "changed since the last commit" in given[0] and "> 'a.txt'" in given[0]
        propose = lambda text: window.core.commands.run("git.propose_message", message=text)
        assert "in the Git pane" in propose("Three is there\n")
        app.wait_until(lambda: window.git_message.value == "Three is there", 10)
        assert "in the Git pane" in propose("Three is there too")
        app.wait_until(lambda: window.git_message.value == "Three is there too", 10)
        window.git_message.value = "mine"
        assert "meanwhile" in propose("again") and window.git_message.value == "mine"
        assert "between 1" in propose("  ")
        window.core.commands.run("git.stage_all")
        window._post(window._git.refresh)
        app.wait_until(lambda: window.git_commit.text == "Commit (1 staged)", 10)
        window._post(lambda: window._git._more_choice(ask))
        app.wait_until(lambda: len(given) == 2, 10)
        assert "is staged" in given[1]
        propose("instead of mine, which was there when it was asked")
        app.wait_until(lambda: window.git_message.value.startswith("instead"), 10)


def test_nothing_changed_has_no_message_to_ask_for(repo):
    with shown(repo) as (window, app):
        app.wait_until(lambda: "Amend the last commit" in window.git_more.items, 10)
        assert not [item for item in window.git_more.items if "agent" in item]


def test_a_message_that_arrives_after_the_user_typed_stays_out(repo):
    write(repo, a_txt="one\ntwo\nthree\n")
    with shown(repo) as (window, app):
        app.wait_until(lambda: "Amend the last commit" in window.git_more.items, 10)
        box, said = window._git.box, []

        def typed_then_proposed():
            window.git_message.value = "what I typed"
            said.append(box._proposed("from the agent"))

        window._post(typed_then_proposed)
        app.wait_until(lambda: said, 10)
        assert window.git_message.value == "what I typed"
        assert "meanwhile" in said[0]
