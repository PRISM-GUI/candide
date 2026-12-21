import json

from candide.agents.history import History, title_of


def test_a_prompted_conversation_is_kept_newest_first(tmp_path):
    file = tmp_path / "agents.json"
    history = History(file)
    history.prompted("claude", "one", "folder", "", "\n  Fix the parser\nplease")
    history.prompted("claude", "two", "worktree", "claude-1", "x" * 200)
    history.prompted("claude", "one", "folder", "", "and the tests")

    entries = History(file).entries()
    assert [(past.conversation, past.title) for past in entries] == [("one", "Fix the parser"), ("two", title_of("x" * 200))]
    assert len(entries[1].title) == 60


def test_a_new_worktree_forgets_the_old_one_of_that_name(tmp_path):
    history = History(tmp_path / "agents.json")
    history.prompted("claude", "one", "worktree", "claude-1", "a")
    history.prompted("claude", "two", "folder", "", "b")
    history.forget_worktree("claude-1")
    assert [past.conversation for past in History(tmp_path / "agents.json").entries()] == ["two"]


def test_a_broken_file_is_no_history(tmp_path):
    file = tmp_path / "agents.json"
    for content in ("{", "[1]", json.dumps([{"agent": "claude"}])):
        file.write_text(content)
        assert History(file).entries() == []


def test_only_the_latest_are_kept():
    history = History(None)
    for number in range(40):
        history.prompted("claude", str(number), "folder", "", "x")
    assert [past.conversation for past in history.entries()][:2] == ["39", "38"]
    assert len(history.entries()) == 30
