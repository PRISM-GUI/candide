"""Continuing a past conversation, with the fake agent, which replays one question and answer."""

import dataclasses

import pytest

from candide.agents.events import MessageChunk, SessionEnded, TurnEnded, UserMessage
from candide.agents.history import History, Past
from candide.core.core import open_workspace
from candide.core.trust import Trust
from tests.agents.test_sessions import Rig, _repo

pytestmark = pytest.mark.timeout(60)


@pytest.fixture
def make(tmp_path):
    root = _repo(tmp_path)
    Trust().trust(root)
    made = []

    def rig():
        core = open_workspace(root)
        made.append(Rig(core, history=History(root / ".candide" / "agents.json")))
        return made[-1]

    yield rig
    for each in made:
        _close(each)


def _close(rig):
    """As closing Candide does; a second time does nothing."""
    if rig.core is not None:
        rig.sessions.close()
        rig.core.close()
        rig.core = None


def _prompted(rig, place):
    session_id = rig.sessions.open("fake", place, False)
    rig.sessions.get(session_id).session.prompt("hello there")
    rig.wait_event(session_id, TurnEnded)
    return session_id


def test_a_session_nobody_prompted_is_not_kept(make):
    rig = make()
    rig.sessions.open("fake", "folder", False)
    _close(rig)
    assert make().sessions.past() == []


def test_a_conversation_continues_in_the_next_run_with_its_replay(make):
    first = make()
    _prompted(first, "folder")
    assert first.sessions.past() == []  # still open
    _close(first)

    rig = make()
    [past] = rig.sessions.past()
    assert (past.title, past.place) == ("hello there", "folder")
    resumed = rig.sessions.resume(past, False)
    assert rig.wait_event(resumed, UserMessage).text == "first question"  # without the preamble
    assert rig.wait_event(resumed, MessageChunk).text == "first answer"
    rig.sessions.get(resumed).session.prompt("more")
    rig.wait_event(resumed, TurnEnded)
    assert "echo: more\n" in rig.text(resumed)  # the preamble is not sent again
    assert "mcp: http" in rig.text(resumed)
    with pytest.raises(ValueError, match="already open"):
        rig.sessions.resume(past, False)


def test_a_worktree_session_continues_in_its_worktree(make):
    first = make()
    session_id = _prompted(first, "worktree")
    wt = first.sessions.get(session_id).worktree
    (wt.path / "work.txt").write_text("the agent's\n")
    _close(first)

    rig = make()
    [past] = rig.sessions.past()
    resumed = rig.sessions.resume(past, False)
    rig.wait_event(resumed, UserMessage)
    assert rig.sessions.get(resumed).worktree == wt
    assert rig.sessions.leftovers() == []


@pytest.mark.parametrize("failing", ["agents.sessions.open_workspace", "mcp_server.start_mcp"])
def test_a_resume_that_fails_leaves_the_worktree(make, monkeypatch, failing):
    first = make()
    wt = first.sessions.get(_prompted(first, "worktree")).worktree
    (wt.path / "work.txt").write_text("the agent's\n")
    _close(first)
    rig = make()

    def broken(*_args, **_kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr(f"candide.{failing}", broken)
    with pytest.raises(RuntimeError, match="broken"):
        rig.sessions.resume(rig.sessions.past()[0], False)
    assert (wt.path / "work.txt").read_text() == "the agent's\n"
    assert rig.sessions.leftovers() == [wt]


def test_a_conversation_the_agent_lost_ends_with_its_reason(make):
    rig = make()
    lost = Past("fake", "lost", "folder", "", "old", 0.0)
    assert "no such conversation" in rig.wait_event(rig.sessions.resume(lost, False), SessionEnded).message


def test_an_agent_that_cannot_load_says_so(make, monkeypatch):
    monkeypatch.setenv("FAKE_NO_LOAD", "1")
    rig = make()
    past = Past("fake", "some", "folder", "", "old", 0.0)
    assert "cannot continue" in rig.wait_event(rig.sessions.resume(past, False), SessionEnded).message


def test_a_made_up_worktree_is_refused(make, tmp_path):
    rig = make()
    past = Past("fake", "some", "worktree", "../../elsewhere", "old", 0.0)
    with pytest.raises(ValueError, match="is gone"):
        rig.sessions.resume(past, False)
    with pytest.raises(ValueError, match="does not say"):
        rig.sessions.resume(dataclasses.replace(past, worktree=""), False)


def test_a_past_session_whose_worktree_was_discarded_is_not_offered(make):
    rig = make()
    rig.sessions.discard(_prompted(rig, "worktree"))
    assert rig.sessions.past() == []
