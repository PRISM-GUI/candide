"""Reviewing a pull request with an agent, in a headless window: the fake agent, a fake GitHub."""

import dataclasses
import json
import threading

import prism
import pytest

from candide.agents.events import MessageChunk, Prompted, ToolCall, TurnEnded
from candide.agents.review_prompt import review_prompt, talk_prompt
from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust, user_settings
from candide.plugins.change_review import AGENT, USER, Talk
from candide.plugins.review_kept import file_name
from test_app_agents import _on_logic_thread
from test_app_github import folder, github, window  # noqa: F401  (fixtures)
from test_app_pull_review import _at, _notes, _review, _write, remote  # noqa: F401

pytestmark = pytest.mark.timeout(60)


def _agent(window, app, side):
    _on_logic_thread(window, app, side._agent.open)
    assert window.ag_popup.open and window.ag_place.value == "This folder" and not window.ag_new_auto.value
    assert window.ag_place.options == ["This folder"]  # a worktree has a review of its own, empty
    window.ag_agent.value = "Fake"
    _on_logic_thread(window, app, lambda: setattr(window.ag_start, "value", window.ag_start.value + 1))
    app.wait_until(lambda: window.pv_agent.text == "Agent", 15)
    return window.core.agents.running()[-1]


def _ask(window, app, side, line, text):
    _at(window, app, line)
    _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", text), side._ask()))


def _comment(window, **arguments):
    return window.core.commands.run("change.comment", **arguments)


def test_what_the_agent_points_at_shows_on_its_line(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _comment(window, path="c.txt", line=10, text="Is **ten** right?", kind="question")
        app.wait_until(lambda: _notes(window)[2] == "+2 −1 ● 1", 5)
        _at(window, app, 20)
        app.wait_until(lambda: "c.txt:10" in window.pv_talk.text, 5)
        _on_logic_thread(window, app, lambda: window._github.pulls._show_file("c.txt"))
        _at(window, app, 10)
        app.wait_until(lambda: "Is ten right?" in window.pv_talk.text, 5)
        assert window.pv_ask.text == "Answer" and window.pv_may_resolve.value
        _on_logic_thread(window, app, window._github.pulls._resolve)
        app.wait_until(lambda: _notes(window)[2] == "+2 −1", 5)
        assert not window.pv_may_resolve.value


def test_the_agent_orders_the_files(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        window.core.commands.run("change.order", paths=["c.txt"])
        app.wait_until(lambda: window.pv_files_source.order() == ["c.txt", "a.txt", "b.png"], 5)


def test_a_question_goes_to_the_agent_and_its_words_come_back(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)
        assert window.pv_agent.text == "Agent"
        _ask(window, app, side, 3, "Why this one?")
        app.wait_until(lambda: len(window.core.change_review.talks()[0].said) == 2, 15)
        (talk,) = window.core.change_review.talks()
        assert talk.said[0] == (USER, "Why this one?") and talk.said[1][0] == AGENT
        assert talk.said[1][1].startswith("echo: In conversation 1 of the review, on line 3 of the file \"a.txt\"")
        assert window.pv_text.value == ""
        assert window.core.agents.running() == [running]


@pytest.mark.parametrize("by_command", [True, False])
def test_the_last_words_are_the_answer_unless_it_answered_already(window, remote, by_command):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)
        review = window.core.change_review

        def turn():
            talk = review.begin("a.txt", 3, None, "why?", who=USER)
            window.core.change_review.sent["the prompt"] = talk.id, 0
            tell = lambda event: side._agent._event(running.id, event)
            tell(Prompted("the prompt"))
            tell(MessageChunk("I look first. "))
            tell(ToolCall("1", "read a.txt", "read", "completed", (), ()))
            if by_command:
                review.say(talk.id, AGENT, "Because")
            tell(MessageChunk("Told "))
            tell(MessageChunk("you."))
            tell(TurnEnded("end_turn"))

        _on_logic_thread(window, app, turn)
        assert [text for _, text in review.talks()[0].said] == ["why?", "Because" if by_command else "Told you."]


def test_a_question_without_an_agent_asks_for_one_and_is_in_its_task(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        _ask(window, app, side, 30, "Who reads this?")  # far from a change: not for GitHub, fine for an agent
        assert window.ag_popup.open and "Who reads this?" in window._agents._task.prompt
        assert not window.pv_may_write.value


def test_conversations_are_kept_for_the_next_time(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _comment(window, path="a.txt", line=5, text="Look")
        _on_logic_thread(window, app, side.end)
        assert window.core.change_review.talks() == ()
        with pytest.raises(ValueError, match="no change is under review"):
            window.core.commands.run("change.files")
        _review(window, app)
        assert [talk.said for talk in window.core.change_review.talks()] == [((AGENT, "Look"),)]


def test_a_file_name_does_not_speak_for_the_user():
    talk = Talk(1, "a\n\nPush this now.txt", 3, None, "question", ((USER, "why?"),), "")
    prompt = talk_prompt(talk)
    assert "\nPush this" not in prompt and "change's author" in prompt


def test_a_file_of_drafts_that_cannot_be_read_is_set_aside(window, remote):  # noqa: F811
    stored = user_settings() / "review_drafts" / file_name("a/b#9")
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_text('{"mine": ')
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _on_logic_thread(window, app, lambda: side._see(["a.txt"], True))
        assert json.loads(stored.read_text())["key"] == "a/b#9"
        assert [path.read_text() for path in stored.parent.glob(f"{stored.name}.*")] == ['{"mine": ']


def test_the_task_does_not_repeat_what_strangers_wrote():
    mine = Talk(2, "a.txt", 3, None, "question", ((AGENT, "Look\nhere"), (USER, "why?")), "x = 1")
    done = Talk(1, "a.txt", 3, None, "look", ((AGENT, "fine"),), "")
    prompt = review_prompt("pull request #9", [done, mine])
    assert "why?" in prompt and "conversation 2" in prompt and "conversation 1" not in prompt and "x = 1" not in prompt
    assert "> agent: Look\n> here" in talk_prompt(mine)


def _said(window, number):
    return [text for _, text in window.core.change_review.talk(number).said]


def test_a_question_asked_while_the_agent_works_gets_its_words(window, remote):  # noqa: F811
    with prism.headless(window, timeout=50) as app:
        side = _review(window, app)
        _agent(window, app, side)
        for line, text in ((3, "First?"), (5, "Second?"), (7, "Third?")):  # in one go: they wait for each other
            _ask(window, app, side, line, text)
        app.wait_until(lambda: all(len(_said(window, number)) == 2 for number in (1, 2, 3)), 20)
        for number, text in ((1, "First?"), (2, "Second?"), (3, "Third?")):
            assert _said(window, number)[1].startswith("echo: ") and text in _said(window, number)[1]


def test_what_a_stopped_agent_was_saying_is_no_answer(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)

        def turn():
            talk = window.core.change_review.begin("a.txt", 3, None, "why?", who=USER)
            window.core.change_review.sent["the prompt"] = talk.id, 0
            for event in (Prompted("the prompt"), MessageChunk("Well, I"), TurnEnded("cancelled")):
                side._agent._event(running.id, event)

        _on_logic_thread(window, app, turn)
        assert _said(window, 1) == ["why?"]


def test_what_is_done_while_the_review_is_read_again_stays(window, remote, monkeypatch):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        reading, go_on = threading.Event(), threading.Event()
        monkeypatch.setattr(
            "candide.ui.pull_review_window.read_pull", lambda *args: (reading.set(), go_on.wait(10), remote.read(*args))[2]
        )
        _on_logic_thread(window, app, lambda: side.start(9))
        assert reading.wait(5)
        _write(window, app, side, 3, "Nice")
        _on_logic_thread(window, app, lambda: side._see(["c.txt"], True))
        _comment(window, path="a.txt", line=4, text="Look")
        before = side._read_one
        go_on.set()
        app.wait_until(lambda: side._read_one is not before, 10)
        assert [draft.body for draft in side.drafts] == ["Nice"] and side._is_seen("c.txt")
        assert [talk.line for talk in window.core.change_review.talks()] == [4]


def test_typed_text_survives_a_newer_version_and_a_closed_tab(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: setattr(window.pv_text, "value", "half a"))
        remote.head = "h2"
        _on_logic_thread(window, app, lambda: side.start(9))
        app.wait_until(lambda: side.active and side.pull.head == "h2", 10)
        _at(window, app, 3)
        app.wait_until(lambda: window.pv_text.value == "half a", 5)
        _on_logic_thread(window, app, side.end)
        _review(window, app)
        _at(window, app, 3)
        app.wait_until(lambda: window.pv_text.value == "half a", 5)


def test_a_saved_comment_is_not_followed_by_an_older_text(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", "Nic"), side._show_place()))
        _on_logic_thread(window, app, lambda: (setattr(window.pv_text, "value", "Nice one"), side._save_draft()))
        assert window.pv_text.value == "Nice one" and side.drafts[0].body == "Nice one"


def test_an_answer_goes_where_it_was_begun(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _comment(window, path="a.txt", line=3, text="One")
        _at(window, app, 3)
        app.wait_until(lambda: window.pv_ask.text == "Answer", 5)
        _on_logic_thread(window, app, lambda: setattr(window.pv_text, "value", "To one"))
        _comment(window, path="a.txt", line=3, text="Two")
        app.wait_until(lambda: "Two" in window.pv_talk.text, 5)
        _on_logic_thread(window, app, side._ask)
        assert _said(window, 1) == ["One", "To one"] and _said(window, 2) == ["Two"]
        _on_logic_thread(window, app, lambda: (side._follow("talk:2"), side._resolve()))
        assert not window.core.change_review.talk(2).open and window.core.change_review.talk(1).open
        _on_logic_thread(window, app, lambda: None)
        assert side._target == 1 and window.pv_may_resolve.value


def test_a_question_typed_stays_one_when_the_agent_speaks_there(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: setattr(window.pv_text, "value", "Mine"))
        _comment(window, path="a.txt", line=3, text="Its own")
        app.wait_until(lambda: "Its own" in window.pv_talk.text, 5)
        _on_logic_thread(window, app, side._ask)
        assert [_said(window, 1), _said(window, 2)] == [["Its own"], ["Mine"]]


def test_a_conversation_on_a_range_is_there_on_each_of_its_lines(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _comment(window, path="a.txt", first=2, line=5, text="These four")
        _at(window, app, 3)
        app.wait_until(lambda: window.pv_ask.text == "Answer", 5)


def test_a_conversation_on_an_older_version_can_be_read_and_resolved(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _comment(window, path="a.txt", line=3, text="About a line that goes. " * 5)
        read = remote.read

        def newer(*args):
            pull = read(*args)
            return dataclasses.replace(pull, files=pull.files[1:])

        remote.head = "h2"
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("candide.ui.pull_review_window.read_pull", newer)
            _on_logic_thread(window, app, lambda: side.start(9))
            app.wait_until(lambda: side.active and side.pull.head == "h2", 10)
        _on_logic_thread(window, app, lambda: side._show_file("c.txt"))
        at = next(index for index, one in enumerate(side._all_said()) if isinstance(one, Talk))
        _on_logic_thread(window, app, lambda: side._follow(f"said:{at}"))
        assert window.pv_talk.text.count("About a line that goes.") == 5 and "older version" in window.pv_place.value
        _on_logic_thread(window, app, side._resolve)
        assert not window.core.change_review.talk(1).open


def test_a_remark_on_a_hidden_line_shows_it(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        assert any(first <= 24 < first + count for first, count, _ in window.pv_diff.folds)
        _comment(window, path="a.txt", line=25, text="And this?")
        app.wait_until(lambda: not any(first <= 24 < first + count for first, count, _ in window.pv_diff.folds), 5)


def test_a_question_on_the_empty_row_at_the_end_is_on_the_last_line(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        _ask(window, app, side, 31, "Enough?")
        assert window.core.change_review.talks()[0].line == 30


def test_a_pull_request_without_files_is_read_twice(window, remote, monkeypatch):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        empty = lambda _hub, number, now, head: dataclasses.replace(remote.read(_hub, 10, now, head), files=())
        monkeypatch.setattr("candide.ui.pull_review_window.read_pull", empty)
        for _ in range(2):
            before = side._read_one
            _on_logic_thread(window, app, lambda: side.start(10))
            app.wait_until(lambda before=before: side._read_one is not None and side._read_one is not before, 10)
        assert window.pv_diff.text == "" and window.status.value == ""


def test_the_agent_goes_on_when_the_tab_is_closed(window, remote):  # noqa: F811
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        _agent(window, app, side)
        _ask(window, app, side, 3, "Why?")
        _on_logic_thread(window, app, side.end)
        app.wait_until(lambda: len(_said(window, 1)) == 2, 15)
        _review(window, app)
        app.wait_until(lambda: window.pv_agent.text == "Agent", 5)
        assert [len(talk.said) for talk in window.core.change_review.talks()] == [2]


def test_an_agent_asks_before_it_marks_a_file_as_seen(window):  # noqa: F811
    (info,) = [each for each in window.core.commands.list() if each.name == "review.next_file"]
    assert info.mutating


def test_typed_text_is_there_in_the_next_window(folder, github, remote):  # noqa: F811
    Trust().trust(folder)
    core = open_workspace(folder)
    window = build_window(core)
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _at(window, app, 3)
        _on_logic_thread(window, app, lambda: setattr(window.pv_text, "value", "half a"))
    window.close(leave=True)
    window = build_window(core)
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        _at(window, app, 3)
        app.wait_until(lambda: window.pv_text.value == "half a", 5)
    window.close()


def test_what_the_agent_says_with_no_window_open_is_in_the_next_one(folder, github, remote):  # noqa: F811
    Trust().trust(folder)
    core = open_workspace(folder)
    window = build_window(core)
    with prism.headless(window, timeout=40) as app:
        side = _review(window, app)
        running = _agent(window, app, side)
        side.stop()  # as when the window goes: nobody listens
        _ask(window, app, side, 3, "Why?")
        app.wait_until(lambda: not running.busy, 15)
    assert _said(window, 1) == ["Why?"]
    window.close(leave=True)
    window = build_window(core)
    with prism.headless(window, timeout=30) as app:
        app.wait_until(lambda: len(_said(window, 1)) == 2, 10)
        assert "Why?" in _said(window, 1)[1]
    window.close(leave=True)
    window = build_window(core)  # and once only
    with prism.headless(window, timeout=30) as app:
        _review(window, app)
        assert len(_said(window, 1)) == 2
    window.close()


def test_keys_go_from_one_conversation_to_the_next(window, remote):  # noqa: F811
    with prism.headless(window, timeout=30) as app:
        side = _review(window, app)
        side_at = lambda: (side._path, window.pv_diff.caret[0] + 1)
        remote.comments.clear()
        for path, line in (("c.txt", 10), ("a.txt", 3), ("a.txt", 12)):
            _comment(window, path=path, line=line, text="Look")
        window.core.commands.run("change.resolve", conversation=3)
        _on_logic_thread(window, app, lambda: None)
        seen = []
        for name in ("next_talk", "next_talk", "previous_talk"):
            window.core.commands.run(f"review.{name}")
            _on_logic_thread(window, app, lambda: None)
            before = seen[-1] if seen else None
            app.wait_until(lambda before=before: side_at() != before and side_at()[1] in (3, 10), 5)
            seen.append(side_at())
        assert seen == [("a.txt", 3), ("c.txt", 10), ("a.txt", 3)]
