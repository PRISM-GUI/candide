"""Who wrote the caret's line, in the status bar."""

from candide.plugins.git_blame import Blamed
from candide.ui.blame_side import YOURS, said
from git_help import commit, git, made, shown


def test_what_is_said():
    assert said(Blamed(1, "a" * 40, "Ada", 1_000, "fix the router"), 1_000 + 21 * 86400) == "Ada, 3 weeks ago: fix the router"
    assert said(Blamed(1, "", "", 0, ""), 5) == YOURS
    assert said(Blamed(1, "a" * 40, "Ada", 1_000, "x" * 99), 1_000).endswith("xxx…")


def test_the_carets_line_and_its_commit_in_the_history(tmp_path):
    root = made(tmp_path, a_txt="one\ntwo\n")
    first = git(root, "rev-parse", "HEAD").strip()
    commit(root, "fix the router", a_txt="one\n2\n")
    with shown(root) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: window.bl_there.value, 10)
        assert window.bl_line.text == "Test, just now: first"
        document = window._documents["a.txt"]
        window._post(lambda: document.set_caret(1, 0))
        app.wait_until(lambda: window.bl_line.text == "Test, just now: fix the router", 10)
        window._post(lambda: document.replace((1, 0), (1, 0), "x"))
        app.wait_until(lambda: window.bl_line.text == YOURS, 10)
        window.bl_line.value += 1
        app.wait_until(lambda: "in no commit yet" in window.status.value, 10)
        window._post(lambda: document.set_caret(0, 0))
        app.wait_until(lambda: window.bl_line.text == "Test, just now: first", 10)
        window.bl_line.value += 1
        app.wait_until(lambda: first in window.log_text.text, 10)
        assert window.git_kind.value == 1
        app.wait_until(lambda: window.log_rows.selection == [0] and window.log_table.commits[0].sha == first, 10)


def test_a_file_git_does_not_have_says_nothing(tmp_path):
    root = made(tmp_path, a_txt="one\n")
    (root / "new.txt").write_text("x\n")
    with shown(root) as (window, app):
        window.open_file("a.txt")
        app.wait_until(lambda: window.bl_there.value, 10)
        window.open_file("new.txt")
        app.wait_until(lambda: "new.txt" in window._documents and not window.bl_there.value, 10)
