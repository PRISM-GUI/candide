"""The manager's link to one project: real `--background` processes, with the fake agent."""

import os
import pathlib
import signal
import sys
import threading
import time

import pytest

from candide.agents.attachments import Attached
from candide.agents.door import Client, DoorError
from candide.agents.events import MessageChunk, PromptImage, Prompted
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


def test_files_and_pictures_go_with_a_message(make, tmp_path):
    (tmp_path / "notes.txt").write_text("far\n")
    (tmp_path / "shot.png").write_bytes(b"one")
    rig = make()
    rig.link.send("look", "m1", attached=[
        Attached("notes.txt", path=tmp_path / "notes.txt"), Attached("Picture 1", PromptImage("image/png", b"two")),
        Attached("shot.png", PromptImage("image/png", b"one"), tmp_path / "shot.png"),
    ])
    _until(lambda: "picture: image/png b25l" in rig.text() and rig.how == "idle")
    assert "file: notes.txt" in rig.text() and "picture: image/png dHdv" in rig.text() and not rig.of("unsent")
    (prompted,) = [event for _id, event, _past in rig.of("event") if isinstance(event, Prompted)]
    assert [(each.name, bool(each.path)) for each in prompted.attached] == [("notes.txt", True), ("Picture 1", False), ("shot.png", True)]
    rig.link.send("large", "m2", attached=[Attached("Picture 1", PromptImage("image/png", bytes(12 * 1024 * 1024)))])
    _until(lambda: rig.of("unsent"))
    assert "too large" in rig.of("unsent")[0][1] and rig.how == "idle"


def test_a_message_starts_the_project_and_is_answered(make):
    rig = make()
    _until(lambda: rig.how == "not started")
    assert entries() == []
    rig.link.send("hello", "m1")
    _until(lambda: rig.how == "starting")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    assert rig.prompts() == ["hello"] and not rig.of("unsent") and rig.of("sent") == [["m1"]]
    said = [about[0] for about in rig.told if about[0] in ("joined", "followed")]
    assert said == ["joined", "followed"]
    _until(lambda: rig.of("changed"))


def test_one_at_work_already_is_joined(make):
    first = make()
    first.link.send("hello", "m1")
    _until(lambda: "hello" in first.text())
    second = make()
    _until(lambda: "hello" in second.text())
    assert all(past for _id, _event, past in second.of("event"))
    second.link.send("again", "m2")
    _until(lambda: "again" in first.text() and "again" in second.text())
    assert len(entries()) == 1


def test_a_killed_project_is_said_and_started_again(make):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.how == "asks you")
    (entry,) = entries()
    os.kill(entry.pid, signal.SIGKILL)
    _until(lambda: rig.how == "not started", 10)
    assert rig.of("ended") == [[]]
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text())
    assert [each.pid for each in entries()] != [entry.pid] and not rig.of("unsent")


def test_in_its_own_window_nothing_starts(make, folder):
    held = claim(folder)
    try:
        rig = make()
        _until(lambda: rig.how == "in its own window")
        rig.link.send("hello", "m1")
        _until(lambda: rig.of("unsent"))
        ((id, why),) = rig.of("unsent")
        assert id == "m1" and "own window" in why
        assert [entry.pid for entry in entries()] == [os.getpid()]
    finally:
        held.release()


def test_an_untrusted_folder_is_not_started(make, folder):
    Trust().ask_about(folder)
    rig = make()
    _until(lambda: rig.how == "not trusted")
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    assert "trust" in rig.of("unsent")[0][1] and entries() == []
    rig.link.trust()
    _until(lambda: rig.how == "not started")
    assert Trust().trusts(folder)


def test_an_agent_that_is_not_there_gives_the_message_back(make):
    rig = make(agent="nobody")
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    assert rig.of("unsent")[0][0] == "m1" and "nobody" in rig.of("unsent")[0][1]


def test_a_process_that_fails_says_why(make, tmp_path):
    (tmp_path / "background.py").write_text("import sys; sys.exit('no such thing')")
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    assert "no such thing" in rig.of("unsent")[0][1]
    _until(lambda: rig.how == "not started")


def test_a_question_is_told_and_answered(make):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.how == "asks you")
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(lambda: rig.how == "idle")
    assert rig.link.picture.questions == () and not rig.of("trouble")


def test_auto_approve_shows_and_is_turned_off(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    assert not rig.link.picture.auto
    rig.link.set_auto(True)
    _until(lambda: rig.link.picture.auto)
    rig.link.set_auto(False)
    _until(lambda: not rig.link.picture.auto)


def test_a_message_for_one_that_asks_does_not_go_to_one_on_auto_approve(make):
    rig = make()
    rig.link.send("hello", "m1", if_it_asks=True)
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    rig.link.set_auto(True)
    rig.link.send("secretly", "m2", if_it_asks=True)
    _until(lambda: rig.of("unsent"))
    assert rig.of("unsent")[0][0] == "m2" and "auto-approve" in rig.of("unsent")[0][1]
    rig.link.send("openly", "m3")
    _until(lambda: "openly" in rig.text())
    assert "secretly" not in rig.text()


def test_a_message_sent_just_before_closing_still_goes(make, folder):
    rig = make()
    rig.link.send("hello", "m1")
    rig.link.close()
    second = make()
    _until(lambda: "hello" in second.text())
    assert not rig.of("unsent")


def test_closing_the_link_leaves_the_project_at_work(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text())
    rig.link.close()
    time.sleep(1)
    (entry,) = entries()
    assert Client(entry).call("state")["agent"]["agent"] == "Fake"


def test_stop_ends_it(make):
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    rig.link.stop()
    _until(lambda: entries() == [] and rig.how == "not started")
    assert not rig.of("trouble")


def test_its_process_does_not_start_in_the_project(make, tmp_path):
    (tmp_path / "background.py").write_text("import os, sys; sys.exit(os.getcwd())")
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("unsent"))
    assert str(tmp_path / "project") not in rig.of("unsent")[0][1]


def test_it_shows_its_window(make):
    rig = make()
    rig.link.show()
    _until(lambda: rig.link.picture.window)


def test_the_changes_are_read(make, folder):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.how == "asks you")
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(lambda: rig.of("changed"))
    assert "a.txt" in rig.link.changes().result(10)


def test_a_message_that_waits_is_in_the_picture_and_comes_back(make):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.how == "asks you")
    rig.link.send("later", "m2")
    _until(lambda: rig.link.picture.waiting == ("later",) and rig.link.picture.busy)
    rig.link.take_back()
    _until(lambda: rig.of("taken") == [["later"]] and rig.link.picture.waiting == ())


def test_an_urgent_message_and_one_delivered_now_do_not_wait_for_the_turn(make):
    rig = make()
    rig.link.send("work", "m1")
    _until(lambda: rig.link.picture.busy)
    rig.link.send("work another way", "m2", urgent=True)
    _until(lambda: len(rig.prompts()) == 2)
    rig.link.send("a third way", "m3")
    _until(lambda: rig.link.picture.waiting == ("a third way",))
    rig.link.deliver_now()
    _until(lambda: rig.prompts() == ["work", "work another way", "a third way"] and rig.how == "idle")


def test_reading_the_changes_holds_nothing_back(make, monkeypatch):
    rig = make()
    rig.link.send("edit", "m1")
    _until(lambda: rig.how == "asks you")
    go = threading.Event()
    monkeypatch.setattr(rig.link, "_diff", lambda: go.wait(30))
    rig.link.changes()
    (question,) = rig.link.picture.questions
    rig.link.answer(question, question["options"][0][0])
    _until(lambda: rig.how == "idle", 10)
    go.set()


def test_one_that_starts_elsewhere_is_waited_for(make, folder):
    held = claim(folder, background=True)
    rig = make()
    try:
        _until(lambda: rig.how == "starting")
        rig.link.send("hello", "m1")
        time.sleep(1)
        assert not rig.of("unsent")
    finally:
        held.release()
    _until(lambda: "hello" in rig.text())


def test_one_that_starts_can_be_stopped(make, tmp_path):
    (tmp_path / "background.py").write_text("import time; time.sleep(60)")
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: rig.how == "starting")
    rig.link.stop()
    _until(lambda: rig.of("unsent") and rig.how == "not started", 10)


def test_a_door_that_does_not_tell_its_past_is_left(make, monkeypatch):
    first = make()
    first.link.send("hello", "m1")
    _until(lambda: "hello" in first.text())
    left = []

    class Stuck(Client):
        def follow(self, on_event):
            raise DoorError("the project does not answer")

        def close(self):
            left.append(self)
            super().close()

    monkeypatch.setattr("candide.manager.link.Client", Stuck)
    make()
    _until(lambda: left)


def test_its_log_is_the_users_only(make):
    from candide.core.trust import user_state

    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: rig.of("sent"))
    (log,) = (user_state() / "manager" / "logs").iterdir()
    assert log.stat().st_mode & 0o077 == 0


def test_following_again_tells_the_whole_conversation_once_more(make):
    """What the user asks when a chat looks wrong: it is told again from its start, as when the manager opens."""
    rig = make()
    rig.link.send("hello", "m1")
    _until(lambda: "hello" in rig.text() and rig.how == "idle")
    rig.told.clear()
    rig.link.follow_again()
    _until(lambda: rig.of("followed"))
    said = [about[0] for about in rig.told if about[0] in ("joined", "followed")]
    assert said == ["joined", "followed"] and rig.prompts() == ["hello"]
    assert all(past for _id, _event, past in rig.of("event"))
