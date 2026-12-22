from candide.plugins.github_model import Comment, Issue, PullRequest, Thread
from candide.ui.github_window import is_github_key, is_mine, thread_key, thread_markdown, thread_title


def test_a_thread_shows_its_text_checks_and_comments():
    thread = Thread(
        "pr", 3, "Fix it", "bob", "OPEN", "<!-- say\nwhy -->It fails<!-- say more", "u", ("bug",),
        (Comment("eve", "2026-12-01", "same"),), (("lint", "passing"), ("build", "failing"), ("docs", "passing")),
    )
    text = thread_markdown(thread)
    assert text.startswith("# Fix it\n\nopen · by bob · bug\n\nIt fails\n\n**Checks**\n\n- ✗ build\n- ✓ 2 passing")
    assert text.endswith("**eve**, 2026-12-01\n\nsame") and "say" not in text


def test_mine_is_what_i_wrote_or_was_given():
    assert is_mine(Issue(1, "", "me", (), ()), "me")
    assert is_mine(Issue(1, "", "bob", (), ("me",)), "me")
    assert not is_mine(PullRequest(1, "", "bob", "b", False, "none"), "me")


def test_keys():
    key = thread_key("issue", 12)
    assert is_github_key(key) and not is_github_key("a.py") and thread_title(key) == "#12"
