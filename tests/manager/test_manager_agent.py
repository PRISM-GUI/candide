"""The manager agent behind a link's face: a real session, with the fake agent."""

import pathlib
import sys
import time

import pytest

from candide.agents.events import MessageChunk, Prompted, SessionEnded, UserMessage
from candide.core.agents import AgentSpec
from candide.core.trust import user_state
from candide.manager.manager_agent import Manager, manager_project

pytestmark = pytest.mark.timeout(60)
_FAKE = pathlib.Path(__file__).parents[1] / "agents" / "fake_agent.py"
_SPEC = AgentSpec("fake", "Fake", (sys.executable, str(_FAKE)))


def _until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


class Rig:
    def __init__(self, agent="fake"):
        self.told: list[tuple] = []
        self.link = Manager(manager_project(agent), lambda _link, *about: self.told.append(about), self._commands, [_SPEC])

    @staticmethod
    def _commands(core):
        core.commands.command("projects.list")(lambda: "none")

    def of(self, what):
        return [more for said, *more in list(self.told) if said == what]

    def events(self, kind):
        return [event for _id, event, _past in self.of("event") if isinstance(event, kind)]

    def text(self):
        return "".join(event.text for event in self.events(MessageChunk))


@pytest.fixture
def make():
    rigs = []

    def one(**how):
        rigs.append(Rig(**how))
        return rigs[-1]

    yield one
    for rig in rigs:
        rig.link.close()


def _idle(rig):
    return lambda: rig.link.picture.how == "idle"


def test_a_message_starts_it_and_is_answered(make):
    rig = make()
    assert rig.link.picture.how == "not started" and not rig.link.began
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text())
    _until(_idle(rig))
    assert rig.of("sent") == [["m1"]] and rig.link.began
    assert [about[0] for about in rig.told if about[0] in ("joined", "followed")] == ["joined", "followed"]
    assert rig.link.picture.session is not None and not rig.link.picture.auto


def test_it_has_the_projects_and_nothing_else(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(_idle(rig))
    text = rig.text()
    assert "projects.list" in text and "the user's own agents" in text
    assert not any(name in text for name in ("git.", "window.", "agents.start", "code."))


def test_the_next_one_takes_the_conversation_up(make):
    first = make()
    first.link.send("hello", "m1")
    _until(_idle(first))
    first.link.close()
    second = make()
    second.link.send("again", "m2")
    _until(lambda: "echo: again" in second.text())
    assert second.events(UserMessage) and [each.text for each in second.events(Prompted)] == ["again"]


def test_an_agent_that_is_not_there_gives_the_message_back(make):
    rig = make(agent="nobody")
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    ((id, why),) = rig.of("unsent")
    assert id == "m1" and "nobody" in why and rig.link.picture.how == "not started"


def test_one_that_dies_says_so_and_starts_again(make):
    rig = make()
    rig.link.send("die", "m1")
    _until(lambda: rig.events(SessionEnded))
    _until(lambda: rig.link.picture.how == "not started")
    rig.link.send("hello", "m2")
    _until(lambda: "echo: hello" in rig.text())


def test_a_question_is_told_and_answered(make):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.link.picture.how == "asks you")
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(_idle(rig))


def test_a_message_waits_and_is_taken_back_as_the_user_wrote_it(make):
    from candide.manager.news import News

    rig, news = make(), News()
    rig.link.send("edit", "m1")
    _until(lambda: rig.link.picture.how == "asks you")
    news.ended("prism", "ok")
    rig.link.send(news.take("later"), "m2")
    _until(lambda: rig.link.picture.waiting == ("later",))
    rig.link.take_back()
    _until(lambda: rig.of("taken") == [["later"]] and rig.link.picture.waiting == ())


def test_waking_one_that_never_began_starts_nothing(make):
    rig = make()
    rig.link.wake("news")
    time.sleep(0.5)
    assert rig.link.picture.how == "not started" and not rig.of("event")


def test_it_is_woken(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(_idle(rig))
    rig.link.wake("news")
    _until(lambda: "echo: news" in rig.text())


def test_closing_does_not_wait(make, monkeypatch):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.link.picture.how == "asks you")
    begin = time.monotonic()
    rig.link.close()
    rig.link.close()
    assert time.monotonic() - begin < 0.2
    _until(lambda: rig.link.closed.wait(0.1))


def test_another_agent_is_another_conversation(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(_idle(rig))
    rig.link.use("other")
    _until(lambda: rig.link.picture.how == "not started")
    rig.link.send("hello", "m2")
    _until(lambda: rig.of("unsent"))
    assert "other" in rig.of("unsent")[0][1]


def test_its_folder_is_the_users_only(make):
    make()
    home = user_state() / "manager" / "home"
    assert home.stat().st_mode & 0o077 == 0 and manager_project("fake").folder == home.resolve()
