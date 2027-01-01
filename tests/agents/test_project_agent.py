"""The one agent of a project that a manager talks to."""

import dataclasses

import time

import pytest
from agents.test_sessions import wait_for, window  # noqa: F401  (a fixture)

from candide.agents.conversation import Conversation, Waiting
from candide.agents.events import (
    Answered, ApprovalAsk, PermissionAsk, SessionEnded, TurnEnded, UserMessage, approval_key, permission_key,
)
from candide.agents.history import History
from candide.agents.project_agent import ProjectAgent
from candide.core.agents import AgentMissing

pytestmark = pytest.mark.timeout(30)
_ALLOW = (("yes", "Allow", "allow_once"),)


@pytest.fixture
def make(window, tmp_path):  # noqa: F811
    def one(conversation="", ask=None):
        history = History(tmp_path / "agents.kept")
        if conversation:
            history.prompted("fake", conversation, "folder", "", "first question")
        rig = window["make"](history=history, ask=ask)
        return rig, ProjectAgent(rig.sessions)

    return one


def test_it_starts_once(make):
    rig, agent = make()
    assert agent.id is None and agent.state() == {"id": None, "agent": "", "busy": False, "waiting": [], "auto": False, "ended": True}
    id = agent.start("fake")
    assert agent.start("fake") == id and len(rig.sessions.running()) == 1
    assert agent.state() == {"id": id, "agent": "Fake", "busy": False, "waiting": [], "auto": False, "ended": False}
    assert agent.send("hello")
    rig.wait_event(id, TurnEnded)


def test_what_the_agent_would_not_get_is_refused(make, tmp_path):
    rig, agent = make()
    id = agent.start("fake")
    session = rig.sessions.get(id).session
    _until(lambda: session.takes_images is not None)
    session._commands = frozenset({"review"})
    file = [{"name": "a.txt", "path": str(tmp_path / "a.txt")}]
    with pytest.raises(RuntimeError, match="takes no files"):
        agent.send("/review it", attached=file)
    session.takes_images = False
    with pytest.raises(RuntimeError, match="takes no pictures"):
        agent.send("look", attached=[{"name": "Picture 1", "picture": "image/png", "data": "b25l"}])
    assert agent.send("look", attached=file)
    rig.wait_event(id, TurnEnded)


def _until(done, seconds=10):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def test_it_takes_up_the_last_conversation(make):
    rig, agent = make("conv-7")
    id = agent.start("fake")
    assert rig.sessions.get(id).conversation == "conv-7"
    assert any(isinstance(event, UserMessage) for _id, event in rig.events)


def test_one_that_cannot_continue_begins_anew(make):
    rig, agent = make("lost")
    id = agent.start("fake")
    assert not rig.sessions.get(id).ended and rig.sessions.get(id).conversation == ""
    assert [running.id for running in rig.sessions.running()] == [id]
    assert agent.send("hello")
    rig.wait_event(id, TurnEnded)


def test_a_new_one_starts_after_the_first_ended(make):
    rig, agent = make()
    first = agent.start("fake")
    rig.sessions.stop(first)
    assert agent.state()["ended"]
    with pytest.raises(RuntimeError, match="no agent"):
        agent.send("hello")
    assert agent.start("fake") != first


def test_with_no_agent_there_is_nothing_to_send_to(make):
    _rig, agent = make()
    with pytest.raises(RuntimeError, match="no agent"):
        agent.send("hello")
    agent.stop_turn()


def _open(*events):
    talk = Conversation()
    for event in events:
        talk.add(event)
    return talk.open_questions()


def test_open_questions_are_those_not_answered():
    ask, approval = PermissionAsk(1, "Edit", _ALLOW, False), ApprovalAsk(1, "build", {})
    chosen = dataclasses.replace(ask, auto=True, chosen="yes")
    assert _open(ask, approval) == [ask, approval]
    assert _open(ask, approval, Answered(permission_key(1), "chose Allow")) == [approval]
    assert _open(ask, approval, Answered(approval_key(1), "allowed")) == [ask]
    assert _open(chosen) == [] and _open(ask, chosen) == []
    assert _open(ask, TurnEnded("cancelled")) == []
    assert _open(ask, approval, SessionEnded("gone")) == []


def test_the_questions_of_every_session_are_told(make):
    rig, agent = make()
    ids = [agent.start("fake"), rig.sessions.open("fake", "worktree", False)]
    for id in ids:
        rig.sessions.submit(id, Waiting("edit"))
    wait_for(lambda: len(rig.sessions.open_questions()) == 2)
    questions = dict(rig.sessions.open_questions())
    assert sorted(questions) == sorted(ids) and all(isinstance(each, PermissionAsk) for each in questions.values())
    assert rig.sessions.choose(ids[0], questions[ids[0]].id, questions[ids[0]].options[0][0])
    assert [id for id, _question in rig.sessions.open_questions()] == [ids[1]]


def test_a_missing_agent_says_so_at_start(make, monkeypatch):
    rig, agent = make()
    monkeypatch.setattr("candide.agents.sessions.resolve_command", lambda spec, outside: AgentMissing("Fake is not installed"))
    with pytest.raises(RuntimeError, match="Fake is not installed"):
        agent.start("fake")
    assert agent.id is None and rig.sessions.running() == []


def test_a_message_that_waits_is_said_and_taken_back(make):
    rig, agent = make(ask=lambda *_: None)
    agent.start("fake")
    agent.send("edit")
    wait_for(lambda: rig.sessions.open_questions())
    agent.send("later")
    assert agent.state()["waiting"] == ["later"]
    assert agent.take_back() == "later" and agent.take_back() is None
    assert agent.state()["waiting"] == []
