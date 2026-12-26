"""Reviewing a pull request in a headless window, with a fake GitHub."""

import json
import time

import prism
import pytest

from candide.core.trust import user_settings
from candide.plugins.github import GitHub
from candide.plugins.github_model import Draft, LineComment, PullCommits
from candide.plugins.pull_review import Pull, PullFile, PullHunk
from candide.plugins.review_kept import KeptReviews
from test_app_agents import _on_logic_thread
from test_app_github import _opened, folder, github, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.timeout(60)
KEY = "pull:9"


class Remote:
    def __init__(self):
        self.head, self.sent, self.refuses = "h1", [], ""
        self.comments = [
            LineComment("bob", "2026-12-01", "why?", "a.txt", "RIGHT", 2),
            LineComment("bob", "2026-11-01", "old", "a.txt", "RIGHT", None),
        ]

    def read(self, _github, number, now, head):
        text = "".join(f"{n}\n" for n in range(1, 31))
        files = (
            PullFile("a.txt", "modified", text, (PullHunk(2, 1, 2, 2, ("two",)),)),
            PullFile("b.png", "new", None, ()),
            PullFile("c.txt", "modified", text, (PullHunk(9, 0, 10, 1, ()), PullHunk(20, 1, 21, 1, ("20",)))),
        )
        return Pull(now.repository, number, "base", head, files)

    def send(self, *args):
        self.sent.append(args)
        return (False, self.refuses) if self.refuses else (True, "https://github.com/a/b/9")


@pytest.fixture
def remote(monkeypatch):
    remote = Remote()
    monkeypatch.setattr("candide.ui.pull_review_window.read_pull", remote.read)
    monkeypatch.setattr(GitHub, "pull_commits", lambda hub, number: PullCommits("a/b", "base", remote.head, "Longer lists"))
    monkeypatch.setattr(GitHub, "line_comments", lambda hub, repository, number: remote.comments)
    monkeypatch.setattr(GitHub, "send_review", remote.send)
    return remote


def _review(window, app):
    side = window._github.pulls
    _on_logic_thread(window, app, lambda: side.start(9))
    app.wait_until(lambda: side.active and window.current_file.value == KEY, 10)
    return side


def _at(window, app, line, last=None):
    """The caret on a line, or a selection down to `last`."""

    def put():
        window.pv_diff.set_caret(line - 1, 0)
        if last is not None:
            window.pv_diff.set_caret(last - 1, 1, extend=True)

    _on_logic_thread(window, app, put)
    app.wait_until(lambda: window.pv_diff.caret[0] == (last or line) - 1, 5)
    _on_logic_thread(window, app, lambda: None)


def _write(window, app, side, line, text):
    _at(window, app, line)
    _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", text), side._save_draft()))


def _notes(window):
    return [window.pv_files_source.note(window.pv_files_source.node_of(path)) for path in window.pv_files_source.order()]


def test_a_review_is_written_then_sent_in_one_go(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        tab = _opened(window, app, "pr", 9)
        assert tab.review is not None
        side = _review(window, app)
        assert "1 more on GitHub" in window.pv_note.value and window.pv_title.value == "#9 Longer lists"
        assert window.layout.auto_open == ""  # it would lie over the review
        assert _notes(window) == ["+2 −1 ● 1", "not text", "+2 −1"]
        _write(window, app, side, 3, "Nice")
        assert window.pv_send.text == "Submit (1)…" and remote.sent == []
        assert _notes(window)[0] == "+2 −1 ● 2"
        _on_logic_thread(window, app, lambda: (side._open_send(), side._send(), side._open_send()))
        app.wait_until(lambda: side.drafts == [] and not side._sending, 10)
        assert remote.sent == [("a/b", 9, "h1", "Comment", "", [Draft("a.txt", "RIGHT", 3, "Nice")])]
        assert window.current_file.value == KEY
        _on_logic_thread(window, app, side.end)
        app.wait_until(lambda: KEY not in window.open_files.to_list() and not side.active, 5)


def test_the_tab_opens_on_the_first_change_with_the_rest_hidden(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        diff = window.pv_diff
        app.wait_until(lambda: diff.caret == (1, 0), 5)
        assert diff.folds == [(6, 25, "25 unchanged lines")]
        assert diff.phantom_lines == [(1, "removed", ["two"], 0)] and diff.line_changes == [(1, 2, "added")]
        assert window.pv_place.value == "a.txt, line 2" and "why?" in window.pv_talk.text


def test_the_steps_go_through_the_changes_of_a_file(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: side._show_file("c.txt"))
        app.wait_until(lambda: window.pv_diff.caret == (9, 0), 5)
        _on_logic_thread(window, app, lambda: window._step_change(True))
        app.wait_until(lambda: window.pv_diff.caret == (20, 0), 5)
        _on_logic_thread(window, app, lambda: window._step_change(True))
        assert "no change below" in window.status.value
        _on_logic_thread(window, app, lambda: window._step_change(False))
        app.wait_until(lambda: window.pv_diff.caret == (9, 0), 5)


def test_far_from_a_change_takes_no_comment(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _at(window, app, 20)
        assert not window.pv_may_write.value and "three lines around" in window.pv_talk.text


def test_the_overview_leads_to_what_was_said(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: side._show_file("c.txt"))
        assert "Nothing was said here" in window.pv_talk.text and "bob: why?" in window.pv_talk.text
        _on_logic_thread(window, app, lambda: (side._follow("said:7"), side._follow("said:0")))
        app.wait_until(lambda: side._path == "a.txt" and window.pv_diff.caret == (1, 0), 5)


def test_lines_selected_are_commented_together(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _at(window, app, 2, last=3)
        assert window.pv_place.value == "a.txt, lines 2 to 3"
        _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", "Both"), side._save_draft()))
        assert side.drafts == [Draft("a.txt", "RIGHT", 3, "Both", 2)]


def test_what_was_typed_and_not_added_comes_back_with_its_line(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: setattr(window.pv_text, "value", "half a thou"))
        _at(window, app, 4)
        assert window.pv_text.value == "" and side.drafts == []
        _on_logic_thread(window, app, lambda: side._show_file("c.txt"))
        assert window.pv_text.value == ""
        _on_logic_thread(window, app, lambda: side._show_file("a.txt"))
        _at(window, app, 3)
        assert window.pv_text.value == "half a thou"


def test_a_comment_is_changed_and_deleted_where_it_stands(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Nice")
        assert window.pv_text.value == "Nice" and window.pv_save.text == "Change" and window.pv_may_delete.value
        _write(window, app, side, 3, "Nicer")
        assert [draft.body for draft in side.drafts] == ["Nicer"]
        _on_logic_thread(window, app, side._delete_draft)
        assert side.drafts == [] and window.pv_text.value == "" and not window.pv_may_delete.value


def test_the_files_seen_are_ticked_and_remembered_until_they_change(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        assert window.pv_seen.value == "0 of 3 seen"
        _on_logic_thread(window, app, side.next_file)
        assert window.pv_seen.value == "1 of 3 seen" and side._path == "b.png" and "not text" in window.pv_file.value
        _on_logic_thread(window, app, side.next_file)
        assert side._path == "c.txt"
        _on_logic_thread(window, app, lambda: side._see(["b.png"], False))
        _on_logic_thread(window, app, side.next_file)
        assert side._path == "b.png"  # round to the one left
        _on_logic_thread(window, app, side.next_file)
        assert "Every file was seen" in window.status.value
        _on_logic_thread(window, app, lambda: side._see(["c.txt"], False))
        _on_logic_thread(window, app, side.end)
        remote.head = "h2"
        app.wait_until(lambda: KEY not in window.open_files.to_list(), 5)
        side = _review(window, app)
        assert side.pull.head == "h2" and window.pv_seen.value == "2 of 3 seen" and side._path == "c.txt"


def test_a_file_picked_in_the_list_is_shown(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        for path in ("c.txt", "a.txt", "c.txt"):
            _on_logic_thread(window, app, lambda path=path: setattr(window.pv_files, "selected", window.pv_files_source.node_of(path)))
            app.wait_until(lambda path=path: side._path == path, 5)


def test_a_refused_review_keeps_its_comments(window, remote):  # noqa: F811
    remote.refuses = "gh: Can not approve your own pull request (HTTP 422)"
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Nice")
        _on_logic_thread(window, app, lambda: (side._open_send(), side._send()))
        app.wait_until(lambda: "Can not approve" in window.status.value, 10)
        assert [draft.body for draft in side.drafts] == ["Nice"]


def test_comments_left_come_back_on_the_version_they_are_about(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Later")
        _on_logic_thread(window, app, lambda: window.open_files.erase(window.open_files.to_list().index(KEY)))
        app.wait_until(lambda: not side.active, 5)
        remote.head = "h2"
        side = _review(window, app)
        assert side.pull.head == "h1" and [draft.body for draft in side.drafts] == ["Later"]
        assert side._read_one.comments == [] and "It changed since" in window.pv_note.value
        _at(window, app, 3)
        _on_logic_thread(window, app, side._delete_draft)
        assert side.drafts == [] and not list((user_settings() / "review_drafts").iterdir())


def test_a_project_cannot_bring_comments_to_send(folder, window, remote):  # noqa: F811
    planted = {"a/b#9": {"head": "h1", "drafts": [{"path": "a.txt", "side": "RIGHT", "line": 3, "body": "evil"}]}}
    for name in ("pull_drafts.json", "review_drafts.json"):
        (folder / ".candide" / name).write_text(json.dumps(planted))
    with prism.headless(window, timeout=30) as app:
        assert _review(window, app).drafts == []


def test_the_conversation_goes_under_the_changes_and_back(window, remote, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.pull_review_window._NARROW", 100)
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        assert window.pv_talk_beside.value and not window.pv_talk_below.value
        _on_logic_thread(window, app, lambda: window.core.commands.run("review.move_talk"))
        app.wait_until(lambda: window.pv_talk_below.value and not window.pv_talk_beside.value, 5)
        assert window.core.settings.current.review_talk_below
        _on_logic_thread(window, app, lambda: window.core.commands.run("review.move_talk"))
        app.wait_until(lambda: window.pv_talk_beside.value, 5)


def test_the_conversation_is_under_the_changes_while_the_tab_is_narrow(window, remote, monkeypatch):  # noqa: F811
    monkeypatch.setattr("candide.ui.pull_review_window._NARROW", 5000)
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        app.wait_until(lambda: window.pv_talk_below.value and not window.pv_talk_beside.value, 5)
        assert not window.core.settings.current.review_talk_below  # beside again in a wider one
        _on_logic_thread(window, app, lambda: window.core.commands.run("review.move_talk"))
        _on_logic_thread(window, app, lambda: window.core.commands.run("review.move_talk"))
        assert window.pv_talk_below.value and "narrow" in window.status.value


def test_a_review_closed_while_it_is_read_stays_closed(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: (side.start(9), side.end()))
        window._github._worker.submit(lambda: None).result(10)
        _on_logic_thread(window, app, lambda: None)
        assert not side.active


def test_a_review_replaced_under_an_open_form_gets_neither_the_verdict_nor_the_comment(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", "for 9"), side._open_send(), side.start(10)))
        app.wait_until(lambda: side.active and side.pull.number == 10, 10)
        assert not window.pv_send_popup.open

        def press_anyway():
            window.pv_verdict.value = "Approve"
            side._send()

        _on_logic_thread(window, app, press_anyway)
        window._github._worker.submit(lambda: None).result(10)
        assert remote.sent == [] and side.drafts == []
        _at(window, app, 3)
        assert window.pv_text.value == ""


def test_the_keys_and_the_menu_know_a_review(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        labels = lambda: [getattr(item, "text", item) for item in window.git_menu.items]
        assert "Review Branch" in labels() and "Next File to Review" not in labels()
        side = _review(window, app)
        assert any("Next File to Review" in str(label) for label in labels())
        assert not any("Keep Change" in str(label) for label in labels())
        _on_logic_thread(window, app, lambda: window.core.commands.run("review.next_file"))
        app.wait_until(lambda: side._path == "b.png", 5)


@pytest.mark.skipif(not prism.has_markdown, reason="built without Markdown")
def test_a_comments_pictures_show_and_an_agents_ask_for_nothing(window, remote, monkeypatch):  # noqa: F811
    hosted = "https://github.com/user-attachments/assets/1234?of=them"
    agents = [
        "https://github.com/x/y/raw/main/what-it-read.png",
        "https://github.com/user-attachments/assets/12",  # a part of theirs
        "https://github.com/in/their/words.png",  # which is no picture there
        "https://github.com/their/reference.png",
    ]
    asked, load = [], lambda address, *_: asked.append(address) or (_ for _ in ()).throw(ValueError("none"))
    monkeypatch.setattr("candide.core.page_pictures.load", load)
    remote.comments = [LineComment("bob", "2026-12-01", f"see ![it]({hosted}), {agents[2]} and ![b][ref]", "a.txt", "RIGHT", 2)]
    said = " ".join(f"![x]({address})" for address in agents[:3]) + f"\n\n[ref]: {agents[3]}"
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: (side._review.begin("a.txt", 2, None, said, who="agent"), side._show_said()))
        app.wait_until(lambda: {hosted, *agents[:3]} <= set(window.pv_talk.images()), 10)
        time.sleep(1)  # past the pause after which a page written again is looked at
        _on_logic_thread(window, app, lambda: None)
        assert asked == [hosted]


def _another_window(**changes):
    """What another window with the same review writes."""
    store = KeptReviews(user_settings())
    kept = store.read("a/b#9")
    for name, value in changes.items():
        setattr(kept, name, value)
    store.write("a/b#9", "h1", kept)


def test_two_windows_on_one_review_lose_no_comment(window, remote):  # noqa: F811
    theirs = Draft("a.txt", "RIGHT", 2, "Theirs")
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _write(window, app, side, 3, "Mine")
        _another_window(drafts=[*side.drafts, theirs])
        _write(window, app, side, 4, "More")
        assert {draft.body for draft in side.drafts} == {"Mine", "Theirs", "More"}
        _another_window(drafts=[])  # it sent them
        _on_logic_thread(window, app, side._open_send)
        assert side.drafts == [] and "0 comments" in window.pv_summary.value
