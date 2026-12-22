"""Reviewing a pull request in a headless window, with a fake GitHub."""

import json

import prism
import pytest

from candide.core.trust import user_settings
from candide.plugins.github import GitHub
from candide.plugins.github_model import Draft, LineComment, PullCommits
from candide.plugins.pull_review import Pull, PullFile, PullHunk
from test_app_agents import _on_logic_thread
from test_app_github import _opened, folder, github, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.timeout(60)
KEY = "pull:9:a.txt"


class Remote:
    def __init__(self):
        self.head, self.sent, self.refuses = "h1", [], ""
        self.comments = [
            LineComment("bob", "2026-12-01", "why?", "a.txt", "RIGHT", 2),
            LineComment("bob", "2026-11-01", "old", "a.txt", "RIGHT", None),
        ]

    def read(self, _github, number, now, head):
        text = "".join(f"{n}\n" for n in range(1, 31))
        files = (PullFile("a.txt", "modified", text, (PullHunk(2, 1, 2, 2, ("two",)),)), PullFile("b.png", "new", None, ()))
        return Pull(now.repository, number, "base", head, files)

    def send(self, *args):
        self.sent.append(args)
        return (False, self.refuses) if self.refuses else (True, "https://github.com/a/b/9")


@pytest.fixture
def remote(monkeypatch):
    remote = Remote()
    monkeypatch.setattr("candide.ui.pull_review_window.read_pull", remote.read)
    monkeypatch.setattr(GitHub, "pull_commits", lambda hub, number: PullCommits("a/b", "base", remote.head))
    monkeypatch.setattr(GitHub, "line_comments", lambda hub, repository, number: remote.comments)
    monkeypatch.setattr(GitHub, "send_review", remote.send)
    return remote


def _review(window, app):
    side = window._github.pulls
    _on_logic_thread(window, app, lambda: side.start(9))
    app.wait_until(lambda: KEY in side._tabs and window.current_file.value == KEY, 10)
    return side


def _write(window, app, side, line, text):
    def write():
        side._tabs[KEY].set_caret(line - 1, 0)
        side.comment_here(KEY)
        assert window.pv_popup.open, window.status.value
        window.pv_text.value = text
        side._save_draft()

    _on_logic_thread(window, app, write)


def test_a_review_is_written_then_sent_in_one_go(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        tab = _opened(window, app, "pr", 9)
        assert tab.review is not None
        side = _review(window, app)
        assert "1 more on GitHub" in window.pv_note.value
        rows = window.pv_rows_source
        assert [rows.label(i) for i in range(rows.root_count())] == ["a.txt (+2 −1, 1 comment)", "b.png (not text, new)"]
        _write(window, app, side, 3, "Nice")
        assert window.pv_send.text == "Submit (1)…" and remote.sent == []
        _on_logic_thread(window, app, lambda: (side._open_send(), side._send(), side._open_send()))
        app.wait_until(lambda: side._drafts == [] and not side._sending, 10)
        assert remote.sent == [("a/b", 9, "h1", "Comment", "", [Draft("a.txt", "RIGHT", 3, "Nice")])]
        assert side._drafts == [] and window.current_file.value == KEY
        _on_logic_thread(window, app, side.end)
        app.wait_until(lambda: KEY not in window.open_files.to_list() and not window.pv_active.value, 5)


def test_a_file_opens_on_its_first_change_and_steps_through_them(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        document = _review(window, app)._tabs[KEY]
        app.wait_until(lambda: document.caret == (1, 0), 5)
        _on_logic_thread(window, app, lambda: (document.set_caret(9, 0), window._step_change(False)))
        app.wait_until(lambda: document.caret == (1, 0), 5)
        _on_logic_thread(window, app, lambda: window._step_change(True))
        assert "no change below" in window.status.value


def test_far_from_a_change_takes_no_comment(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: (side._tabs[KEY].set_caret(20, 0), side.comment_here(KEY)))
        assert not window.pv_popup.open and "three lines around" in window.status.value


def test_a_refused_review_keeps_its_comments(window, remote):  # noqa: F811
    remote.refuses = "gh: Can not approve your own pull request (HTTP 422)"
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Nice")
        _on_logic_thread(window, app, lambda: (side._open_send(), side._send()))
        app.wait_until(lambda: "Can not approve" in window.status.value, 10)
        assert [draft.body for draft in side._drafts] == ["Nice"]


def test_comments_left_come_back_on_the_version_they_are_about(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Later")
        _on_logic_thread(window, app, side.end)
        remote.head = "h2"
        app.wait_until(lambda: KEY not in window.open_files.to_list(), 5)
        side = _review(window, app)
        assert side._pull.head == "h1" and [draft.body for draft in side._drafts] == ["Later"]
        assert side._comments == [] and "It changed since" in window.pv_note.value
        _on_logic_thread(window, app, lambda: (side._edit(side._drafts[0], side._drafts[0]), side._delete_draft()))
        assert side._drafts == [] and json.loads((user_settings() / "review_drafts.json").read_text()) == {}


def test_a_project_cannot_bring_comments_to_send(folder, window, remote):  # noqa: F811
    planted = {"a/b#9": {"head": "h1", "drafts": [{"path": "a.txt", "side": "RIGHT", "line": 3, "body": "evil"}]}}
    for name in ("pull_drafts.json", "review_drafts.json"):
        (folder / ".candide" / name).write_text(json.dumps(planted))
    with prism.headless(window, timeout=30) as app:
        assert _review(window, app)._drafts == []


def test_a_review_closed_while_it_is_read_stays_closed(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: (side.start(9), side.end()))
        window._github._worker.submit(lambda: None).result(10)
        _on_logic_thread(window, app, lambda: None)
        assert side._pull is None and not window.pv_active.value


def test_a_review_replaced_under_an_open_form_gets_neither_the_verdict_nor_the_comment(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: (side._open_send(), side._edit(Draft("a.txt", "RIGHT", 3, "")), side.start(10)))
        app.wait_until(lambda: side._pull is not None and side._pull.number == 10, 10)
        assert not window.pv_send_popup.open and not window.pv_popup.open

        def press_anyway():
            window.pv_text.value, window.pv_verdict.value = "for 9", "Approve"
            side._save_draft()
            side._send()

        _on_logic_thread(window, app, press_anyway)
        window._github._worker.submit(lambda: None).result(10)
        assert remote.sent == [] and side._drafts == []
