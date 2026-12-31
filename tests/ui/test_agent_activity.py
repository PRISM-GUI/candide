"""What an agent session does, in its tab and under its chat."""

import pytest

from candide.agents.events import MessageChunk, Prompted, SessionEnded, ThoughtChunk, ToolCall, TurnEnded
from candide.ui.agent_activity import Activity, duration, status_line, tab_mark, tab_tone


def _tool(title, status):
    return ToolCall("1", title, "execute", status, (), ())


def _told(*events, began_at=None):
    activity = Activity()
    for event in events:
        activity.apply(event)
        if began_at is not None:
            activity.timed(event, began_at)
    return activity


def test_what_a_working_agent_does_is_said_with_its_time():
    activity = _told(Prompted("go"), began_at=100.0)
    assert status_line(activity, False, 132.4) == "Working… (32 s)"
    activity.apply(ThoughtChunk("hmm"))
    assert status_line(activity, False, 132.4) == "Thinking… (32 s)"
    activity.apply(_tool("meson compile -C build", "in_progress"))
    assert status_line(activity, False, 200.0) == "Running meson compile -C build… (1 min 40 s)"
    activity.apply(_tool("", "completed"))
    activity.apply(MessageChunk("done"))
    assert status_line(activity, False, 200.0) == "Working… (1 min 40 s)"
    assert tab_mark(activity, False, False) == " ⋯"


@pytest.mark.parametrize("reason, said, mark", [("end_turn", "Done in 12 s", ""), ("cancelled", "Stopped in 12 s", ""), ("error", "Failed in 12 s", " · failed")])
def test_how_a_turn_ended_is_said(reason, said, mark):
    activity = _told(Prompted("go"), began_at=10.0)
    activity.apply(TurnEnded(reason))
    activity.timed(TurnEnded(reason), 22.0)
    assert status_line(activity, False, 99.0) == said
    assert tab_mark(activity, False, False) == mark


def test_a_conversation_read_again_has_no_times():
    activity = _told(Prompted("go"), TurnEnded("end_turn"))
    assert status_line(activity, False, 5.0) == "Done"


def test_a_question_comes_first_then_the_answer_not_read():
    working = _told(Prompted("go"))
    assert status_line(working, True, 0.0) == "Waiting for your answer"
    assert tab_mark(working, True, True) == " ● asks"
    done = _told(Prompted("go"), TurnEnded("end_turn"))
    assert tab_mark(done, False, True) == " ●" and tab_mark(done, False, False) == ""


def test_before_the_first_prompt_nothing_is_said_and_an_ended_session_says_so():
    assert status_line(Activity(), False, 0.0) == "" and tab_mark(Activity(), False, False) == ""
    ended = _told(Prompted("go"), SessionEnded("bye"))
    assert status_line(ended, False, 0.0) == "The session ended" and tab_mark(ended, False, False) == " · ended"


def test_a_long_title_is_cut():
    activity = _told(Prompted("go"), _tool("x" * 200 + "\nsecond line", "pending"))
    assert status_line(activity, False, 0.0) == f"Running {'x' * 79}……"
    assert duration(59.9) == "59 s" and duration(-1) == "0 s"


def test_the_dot_of_a_tab_says_the_same_as_its_words():
    working, ended, failed = Activity(), Activity(), Activity()
    working.apply(Prompted("go"))
    ended.apply(SessionEnded("bye"))
    failed.apply(TurnEnded("error"))
    assert [tab_tone(working, True, True), tab_tone(working, False, False), tab_tone(ended, False, False)] == ["warning", "info", "muted"]
    assert [tab_tone(failed, False, False), tab_tone(Activity(), False, True), tab_tone(Activity(), False, False)] == ["error", "added", None]
