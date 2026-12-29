"""The manager agent behind a link's face: a real session, with the fake agent."""

import pathlib
import sys
import time

import pytest

from candide.agents.events import MessageChunk, OptionsChanged, Prompted, SessionEnded, UserMessage
from candide.core.agents import AgentSpec
from candide.core.trust import Trust, user_state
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
    assert "## projects\nlist" in text and "the user's own agents" in text
    assert not any(f"## {group}" in text for group in ("git", "window", "agents", "code"))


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
    assert manager_project("fake").folder == home.resolve()
    if sys.platform != "win32":  # Windows has no permission bits: a folder there is as private as the one it is in
        assert home.stat().st_mode & 0o077 == 0


def _values(rig):
    return {option.id: option.value for option in rig.events(OptionsChanged)[-1].options}


def test_its_model_is_its_own_and_kept(make):
    from candide.agents.sessions import general_preferences

    general_preferences().picked("fake", "model", "haiku")
    first = make()
    first.link.send("hello", "m1")
    _until(_idle(first))
    model, before = next((id, value) for id, value in _values(first).items() if id == "model")
    other = next(each.value for option in first.events(OptionsChanged)[-1].options if option.id == model for each in option.values if each.value != before)
    first.link.set_option(model, other)
    _until(lambda: _values(first)[model] == other)
    _until(lambda: (user_state() / "manager" / "home" / ".candide" / "agent-options.json").exists())
    first.link.close()
    assert general_preferences().of("fake") == {"model": "haiku"}  # a project's agent keeps its own
    second = make()
    second.link.use("fake", "")
    second.link.send("hello", "m2")
    _until(_idle(second))
    _until(lambda: _values(second)[model] == other)


def test_its_model_is_chosen_before_it_runs_and_holds_for_the_conversation_taken_up(make):
    first = make()
    first.link.send("hello", "m1")
    _until(_idle(first))
    _until(lambda: first.link.known_options())
    first.link.close()
    second = make()
    model = next(option for option in second.link.known_options() if option.category == "model")
    other = next(each.value for each in model.values if each.value != model.value)
    second.link.set_option(model.id, other)
    _until(lambda: second.of("options"))
    assert next(option.value for option in second.link.known_options() if option.id == model.id) == other
    second.link.send("again", "m2")
    _until(lambda: "echo: again" in second.text())
    assert [event.options for event in second.events(OptionsChanged)][0] and _values(second)[model.id] == other
    assert [each.title for each in second.link.past("fake")] == ["hello"]  # taken up, not a new one


def test_a_past_conversation_goes_on_and_a_new_one_begins(make):
    rig = make()
    for text, conversation in (("first", None), ("second", "")):
        rig.link.use("fake", conversation)
        rig.link.send(text, text)
        _until(lambda: text in rig.text())
        _until(_idle(rig))
    assert [each.title for each in rig.link.past("fake")] == ["second", "first"]
    rig.link.use("fake", rig.link.past("fake")[1].conversation)
    rig.link.send("again", "again")
    _until(lambda: "echo: again" in rig.text())
    assert [each.title for each in rig.link.past("fake")] == ["first", "second"]


def test_a_conversation_that_is_gone_is_said_then_the_last_one_goes_on(make):
    rig = make()
    rig.link.use("fake", "nobody-has-it")
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    assert "does not have that conversation" in rig.of("unsent")[0][1]
    rig.link.send("hello", "m2")
    _until(lambda: "hello" in rig.text())


def test_what_is_cloned_in_its_folder_is_not_trusted(make):
    home = user_state() / "manager" / "home"
    Trust().trust(home)  # as Candide did
    make()
    assert not Trust().trusts(home / "clone")
    Trust().trust(home / "mine")
    rig = make()
    assert Trust().trusts(home / "mine")  # the user's own answer holds
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text())  # and it works all the same


def test_its_model_is_known_before_its_first_run_from_any_session_of_that_agent(make, tmp_path):
    from candide.agents.sessions import Sessions, general_preferences
    from candide.core.core import open_workspace

    rig = make()
    assert rig.link.known_options() == ()
    Trust().trust(tmp_path)
    core = open_workspace(tmp_path)
    sessions = Sessions(core, agents=[_SPEC])
    try:
        sessions.open("fake", "folder", False)
        _until(lambda: rig.link.known_options())
    finally:
        sessions.close()
        core.close()
    assert {option.category for option in rig.link.known_options()} <= {"model", "thought_level"}
    model = next(option for option in rig.link.known_options() if option.category == "model")
    other = next(each.value for each in model.values if each.value != model.value)
    general_preferences().picked("fake", "model", other)
    assert next(option.value for option in rig.link.known_options() if option.id == model.id) == other
    rig.link.set_option(model.id, model.value)
    _until(lambda: rig.of("options"))
    rig.link.send("hello", "m1")
    _until(_idle(rig))
    assert _values(rig)[model.id] == model.value and general_preferences().of("fake")["model"] == other
