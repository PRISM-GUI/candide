"""The manager's link to one project: real `--background` processes, with the fake agent."""

import os
import pathlib
import signal
import sys
import time

import pytest

from candide.agents.door import Client
from candide.agents.events import MessageChunk, Prompted
from candide.core.registry import claim, entries
from candide.core.trust import Trust
from candide.manager.link import Link
from candide.manager.project_list import Project

pytestmark = [pytest.mark.timeout(120), pytest.mark.skipif(os.name == "nt", reason="kills by signal")]

_FAKE_AGENT = pathlib.Path(__file__).parents[1] / "agents" / "fake_agent.py"
_BACKGROUND = """
import pathlib, sys
from candide.core import herdr
from candide.core.agents import AgentSpec
import candide.agents.sessions, candide.ui.agents_window, prism
from candide import background
herdr.program = lambda: None
prism.has_syntax = False
spec = AgentSpec(name="fake", title="Fake", command=(sys.executable, {agent!r}))
candide.agents.sessions.load_agents = candide.ui.agents_window.load_agents = lambda: [spec]
sys.exit(background.run(pathlib.Path(sys.argv[1])))
"""


def _until(done, seconds=40):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


class Rig:
    def __init__(self, folder, script, agent="fake"):
        self.told: list[tuple] = []
        self.command = lambda each: [sys.executable, str(script), str(each)]
        self.link = Link(Project(folder, agent, "project"), lambda *about: self.told.append(about[1:]), self.command)

    def of(self, what):
        return [more for said, *more in list(self.told) if said == what]

    def text(self):
        return "".join(event.text for _id, event, _past in self.of("event") if isinstance(event, MessageChunk))

    def prompts(self):
        return [event.text for _id, event, _past in self.of("event") if isinstance(event, Prompted)]

    @property
    def how(self):
        return self.link.picture.how


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "a.txt").write_text("one\n")
    Trust().trust(folder)
    return folder


@pytest.fixture
def make(folder, tmp_path, monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "offscreen")
    script = tmp_path / "background.py"
    script.write_text(_BACKGROUND.format(agent=str(_FAKE_AGENT)))
    rigs = []

    def one(**how):
        rigs.append(Rig(folder, script, **how))
        return rigs[-1]

    yield one
    for rig in rigs:
        rig.link.close()
    for entry in entries():
        if entry.pid != os.getpid():
            os.kill(entry.pid, signal.SIGKILL)


def test_a_message_starts_the_project_and_is_answered(make):
    rig = make()
    _until(lambda: rig.how == "not started")
    assert entries() == []
    rig.link.send("hello")
    _until(lambda: rig.how == "starting")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    assert rig.prompts() == ["hello"] and not rig.of("unsent")
    _until(lambda: rig.of("changed"))


def test_one_at_work_already_is_joined(make):
    first = make()
    first.link.send("hello")
    _until(lambda: "hello" in first.text())
    second = make()
    _until(lambda: "hello" in second.text())
    assert all(past for _id, _event, past in second.of("event"))
    second.link.send("again")
    _until(lambda: "again" in first.text() and "again" in second.text())
    assert len(entries()) == 1


def test_a_killed_project_is_said_and_started_again(make):
    rig = make()
    rig.link.send("edit")
    _until(lambda: rig.how == "asks you")
    (entry,) = entries()
    os.kill(entry.pid, signal.SIGKILL)
    _until(lambda: rig.how == "not started", 10)
    assert rig.of("ended") == [[]]
    rig.link.send("hello")
    _until(lambda: "hello" in rig.text())
    assert [each.pid for each in entries()] != [entry.pid] and not rig.of("unsent")


def test_in_its_own_window_nothing_starts(make, folder):
    held = claim(folder)
    try:
        rig = make()
        _until(lambda: rig.how == "in its own window")
        rig.link.send("hello")
        _until(lambda: rig.of("unsent"))
        ((text, why),) = rig.of("unsent")
        assert text == "hello" and "own window" in why
        assert [entry.pid for entry in entries()] == [os.getpid()]
    finally:
        held.release()


def test_an_untrusted_folder_is_not_started(make, folder):
    Trust().ask_about(folder)
    rig = make()
    _until(lambda: rig.how == "not trusted")
    rig.link.send("hello")
    _until(lambda: rig.of("unsent"))
    assert "trust" in rig.of("unsent")[0][1] and entries() == []


def test_an_agent_that_is_not_there_gives_the_message_back(make):
    rig = make(agent="nobody")
    rig.link.send("hello")
    _until(lambda: rig.of("unsent"))
    assert rig.of("unsent")[0][0] == "hello" and "nobody" in rig.of("unsent")[0][1]


def test_a_process_that_fails_says_why(make, tmp_path):
    (tmp_path / "background.py").write_text("import sys; sys.exit('no such thing')")
    rig = make()
    rig.link.send("hello")
    _until(lambda: rig.of("unsent"))
    assert "no such thing" in rig.of("unsent")[0][1]
    _until(lambda: rig.how == "not started")


def test_a_question_is_told_and_answered(make):
    rig = make()
    rig.link.send("edit")
    _until(lambda: rig.how == "asks you")
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(lambda: rig.how == "idle")
    assert rig.link.picture.questions == () and not rig.of("trouble")


def test_auto_approve_shows_and_is_turned_off(make):
    rig = make()
    rig.link.send("hello")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    assert not rig.link.picture.auto
    rig.link.set_auto(True)
    _until(lambda: rig.link.picture.auto)
    rig.link.set_auto(False)
    _until(lambda: not rig.link.picture.auto)


def test_a_message_sent_just_before_closing_still_goes(make, folder):
    rig = make()
    rig.link.send("hello")
    rig.link.close()
    second = make()
    _until(lambda: "hello" in second.text())
    assert not rig.of("unsent")


def test_closing_the_link_leaves_the_project_at_work(make):
    rig = make()
    rig.link.send("hello")
    _until(lambda: "hello" in rig.text())
    rig.link.close()
    time.sleep(1)
    (entry,) = entries()
    assert Client(entry).call("state")["agent"]["agent"] == "Fake"


def test_stop_ends_it(make):
    rig = make()
    rig.link.send("hello")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    rig.link.stop()
    _until(lambda: entries() == [] and rig.how == "not started")
    assert not rig.of("trouble")


def test_its_process_does_not_start_in_the_project(make, tmp_path):
    (tmp_path / "background.py").write_text("import os, sys; sys.exit(os.getcwd())")
    rig = make()
    rig.link.send("hello")
    _until(lambda: rig.of("unsent"))
    assert str(tmp_path / "project") not in rig.of("unsent")[0][1]


def test_it_shows_its_window(make):
    rig = make()
    rig.link.show()
    _until(lambda: rig.link.picture.window)


def test_the_changes_are_read(make, folder):
    rig = make()
    rig.link.send("edit")
    _until(lambda: rig.how == "asks you")
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(lambda: rig.of("changed"))
    assert "a.txt" in rig.link.changes().result(10)
