"""The door of a background project: other processes of the same user talk to it."""

import dataclasses
import errno
import inspect
import json
import multiprocessing.connection as connection
import os
import pathlib
import threading
import time

import pytest
from agents.test_sessions import _git, wait_for, window  # noqa: F401  (a fixture)

from candide.agents import door as door_module
from candide.agents import events
from candide.agents.door import Client, Door, DoorError, event_data
from candide.agents.project_agent import ProjectAgent
from candide.agents.project_calls import how_it_is, project_calls
from candide.core.registry import Entry

pytestmark = pytest.mark.timeout(30)


@pytest.fixture
def opened(window):  # noqa: F811
    rig = window["make"](ask=lambda *_: None)
    agent = ProjectAgent(rig.sessions)

    def fail():
        raise ValueError("not like that")

    door = Door({**project_calls(window["core"], rig.sessions, agent), "fail": fail, "add": lambda a, b: a + b}, rig.sessions)
    clients = []

    def client(key=None):
        clients.append(Client(Entry(pathlib.Path("p"), os.getpid(), door.address, key or door.key)))
        return clients[-1]

    yield rig, door, client, window
    for each in clients:
        each.close()
    door.close()


def _follow(client):
    told = []
    client.follow(lambda *about: told.append(about))
    return told


def test_a_call_and_its_answer(opened):
    _rig, _door, client, _window = opened
    assert client().call("add", a=1, b=2) == 3


def test_an_error_comes_back_in_words(opened):
    _rig, _door, client, _window = opened
    asking = client()
    with pytest.raises(DoorError, match="not like that"):
        asking.call("fail")
    with pytest.raises(DoorError, match="no agent works"):
        asking.call("send", text="hello")
    assert asking.call("add", a=1, b=1) == 2


def test_a_wrong_key_gets_nothing(opened):
    _rig, _door, client, _window = opened
    with pytest.raises(DoorError):
        client("0" * 64)
    assert client().call("add", a=1, b=1) == 2


def test_an_unknown_call_and_garbage_harm_nobody(opened):
    _rig, door, client, _window = opened
    asking = client()
    with pytest.raises(DoorError, match="meson.build"):
        asking.call("meson.build")
    with pytest.raises(DoorError):
        asking.call("add", wrong=1)
    for garbage in (b"\xff\xfe", b"[]", b"3", b'{"id": 1}', b'{"id": 1, "call": "add", "args": 3}', b"[" * 100_000):
        raw = connection.Client(door.address, authkey=bytes.fromhex(door.key))
        raw.send_bytes(garbage)
        raw.close()
    assert asking.call("add", a=1, b=1) == 2


def test_a_silent_client_does_not_hold_the_door(opened):
    _rig, door, client, _window = opened
    silent = connection.Client(door.address)  # never answers the challenge
    assert client().call("add", a=1, b=1) == 2
    silent.close()


def test_a_client_that_does_not_read_is_dropped(opened, monkeypatch):
    rig, door, client, _window = opened
    monkeypatch.setattr(door_module, "_BEHIND", 50)
    id = rig.sessions.open("fake", "folder", False)
    raw = connection.Client(door.address, authkey=bytes.fromhex(door.key))
    raw.send_bytes(json.dumps({"id": 1, "call": "follow", "args": {}}).encode())
    wait_for(lambda: len(rig.sessions._followers) == 1)
    before = time.monotonic()
    for _ in range(300):
        rig.sessions.note(id, "x" * 20_000)
    assert time.monotonic() - before < 5
    wait_for(lambda: not rig.sessions._followers)
    assert client().call("add", a=1, b=1) == 2
    raw.close()


def test_following_tells_the_past_then_the_rest_once(opened):
    rig, _door, client, _window = opened
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.note(id, "note 0")
    going = threading.Event()

    def more():
        for number in range(1, 400):
            rig.sessions.note(id, f"note {number}")
            if number == 20:
                going.set()

    noting = threading.Thread(target=more)
    noting.start()
    going.wait(5)
    told = _follow(client())
    noting.join()

    def notes():
        return [data["text"] for _id, name, data, _past in told if name == "Notice"]

    wait_for(lambda: len(notes()) >= 400)
    assert notes() == [f"note {number}" for number in range(400)]
    pasts = [past for *_about, past in told]
    assert pasts[0] and pasts == sorted(pasts, reverse=True)


def test_an_approval_answered_twice_counts_once(opened):
    rig, _door, client, _window = opened
    asking = client()
    id = asking.call("start", agent="fake")
    told = _follow(asking)
    asking.call("send", text="edit")
    wait_for(lambda: asking.call("questions"))
    (question,) = asking.call("questions")
    assert how_it_is(asking.call("state")) == "asks you"
    assert question["session"] == id and question["kind"] == "permission"
    how = {"session": id, "kind": "permission", "question": question["id"]}
    with pytest.raises(DoorError, match="no such answer"):
        asking.call("answer", **how, option="whatever")
    option = question["options"][0][0]
    assert asking.call("answer", **how, option=option) is True
    assert client().call("answer", **how, option=option) is False
    wait_for(lambda: not rig.sessions.is_busy(id))
    time.sleep(0.1)
    assert how_it_is(asking.call("state")) == "idle"
    assert [name for _id, name, _data, _past in told].count("Answered") == 1 and asking.call("questions") == []


def test_a_command_is_allowed_or_not_through_the_door(opened):
    rig, _door, client, window = opened  # noqa: F811
    asking = client()
    id = asking.call("start", agent="fake")
    info = next(each for each in window["core"].commands.list() if each.name == "demo.delete")
    said = []
    for option in ("allow", "refuse"):
        thread = threading.Thread(target=lambda: said.append(rig.sessions._approve(id, info, {"path": "x"})))
        thread.start()
        wait_for(lambda: asking.call("questions"))
        (question,) = asking.call("questions")
        assert (question["kind"], question["command"], question["arguments"]) == ("approval", "demo.delete", {"path": "x"})
        assert asking.call("answer", session=id, kind="approval", question=question["id"], option=option)
        thread.join(5)
    assert said == [True, False]


_EVENTS = [
    each for _name, each in inspect.getmembers(events, dataclasses.is_dataclass)
    if each not in (events.Diff, events.PromptImage, events.WentWith, events.OptionValue, events.Option, events.Limit, events.Command)
]


@pytest.mark.parametrize("kind", _EVENTS, ids=lambda kind: kind.__name__)
def test_every_event_can_be_told(kind):
    made = {
        "options": (events.Option("m", "Model", "model", "a", (events.OptionValue("a", "A"),)),),
        "diffs": (events.Diff("a", None, "b"),), "limits": (events.Limit("5h", 3.0, None),),
        "commands": (events.Command("a", "b"),), "arguments": {"path": pathlib.Path("a")}, "entries": (("a", "pending"),),
        "attached": (events.WentWith("a.txt", "/a.txt"),),
    }
    event = kind(**{field.name: made.get(field.name, "x") for field in dataclasses.fields(kind)})
    told = json.loads(json.dumps(event_data(event)))
    assert set(told) == {field.name for field in dataclasses.fields(kind)}


def test_the_state_says_who_works(opened):
    rig, _door, client, window = opened  # noqa: F811
    asking = client()
    assert asking.call("state")["agent"]["ended"] and asking.call("state")["sessions"] == []
    id = asking.call("start", agent="fake")
    asking.call("set_auto", on=True)
    state = asking.call("state")
    assert state["agent"]["agent"] == "Fake" and state["agent"]["auto"] and state["window"] is False
    assert state["folder"] == str(window["core"].workspace.root)
    assert [(each["id"], each["agent"], each["place"], each["busy"]) for each in state["sessions"]] == [(id, "Fake", "folder", False)]


def test_changes_are_gits(opened):
    _rig, _door, client, window = opened  # noqa: F811
    root = window["core"].workspace.root
    (root / "a.txt").write_text("one\nthree\n")
    (root / "new.txt").write_text("fresh\n")
    asking = client()
    assert [each["path"] for each in asking.call("changes")] == ["a.txt", "new.txt"]
    assert "+three" in asking.call("diff", path="a.txt") and "+fresh" in asking.call("diff", path="new.txt")
    _git(root, "add", "a.txt")
    assert "+three" in asking.call("diff", path="a.txt")
    for elsewhere in ("/etc/passwd", "../outside", "--output=x", "b.txt"):
        with pytest.raises(DoorError, match="has not changed"):
            asking.call("diff", path=elsewhere)


def test_a_closed_door_ends_its_clients(opened):
    _rig, door, client, _window = opened
    asking = client()
    before = time.monotonic()
    door.close()
    with pytest.raises(DoorError):
        asking.call("add", a=1, b=1)
    assert time.monotonic() - before < 3
    with pytest.raises(DoorError):
        client()


def test_an_answer_leaves_before_the_door_closes(window):  # noqa: F811
    rig = window["make"]()
    for _ in range(20):
        doors = []
        doors.append(Door({"quit": lambda: threading.Thread(target=doors[0].close).start()}, rig.sessions))
        asking = Client(Entry(pathlib.Path("p"), 0, doors[0].address, doors[0].key))
        assert asking.call("quit") is None
        asking.close()


def test_what_the_agent_says_it_changed_without_git():
    from candide.agents.project_calls import said_changes

    calls = [
        events.ToolCall("1", "Edit", "edit", "completed", ("a.txt",), (events.Diff("a.txt", "one\n", "two\n"),)),
        events.ToolCall("2", "Edit", "edit", "completed", ("a.txt",), (events.Diff("a.txt", "two\n", "three\n"),)),
        events.ToolCall("3", "Write", "edit", "completed", ("b.txt",), (events.Diff("b.txt", None, "new\n"),)),
    ]
    said = said_changes([events.Prompted("go"), *calls])
    assert list(said) == ["a.txt", "b.txt"]
    assert "-one" in said["a.txt"] and "+three" in said["a.txt"] and "+new" in said["b.txt"]


def test_an_unknown_event_is_nothing():
    assert door_module.event_of("Newer", {"text": "a"}) is None
    assert door_module.event_of("Notice", {"words": "a"}) is None
    assert door_module.event_of("Path", {}) is None


def test_a_slow_start_holds_no_other_call(window):  # noqa: F811
    rig = window["make"]()
    go = threading.Event()
    door = Door({"start": lambda: go.wait(10), "add": lambda a, b: a + b}, rig.sessions)
    asking = Client(Entry(pathlib.Path("p"), 0, door.address, door.key))
    said = []
    starting = threading.Thread(target=lambda: said.append(asking.call("start")))
    try:
        starting.start()
        time.sleep(0.1)
        assert asking.call("add", a=1, b=2, seconds=2) == 3 and said == []
        go.set()
        starting.join(5)
        assert said == [True]
    finally:
        go.set()
        asking.close()
        door.close()


_SAID = [
    events.UserMessage("a"),
    events.Prompted("a", "14:02", (events.WentWith("a.txt", "/a.txt"), events.WentWith("Picture 1"))), events.Led(1, "Claude"), events.ApprovalAsk(3, "build", {"path": "a"}),
    events.Answered("permission-1", "allowed"), events.WaitingChanged(), events.MessageChunk("a"), events.ThoughtChunk("a"),
    events.ToolCall("t", "Edit", "edit", "completed", ("a",), (events.Diff("a", None, "b"),)),
    events.PermissionAsk(1, "Edit", (("yes", "Allow", "allow_once"),), False), events.TurnEnded("end_turn"),
    events.SessionEnded("gone"), events.Notice("a", "k"), events.Usage(1, 2, None, ""),
    events.OptionsChanged((events.Option("m", "Fast", "", True, (events.OptionValue(False, "Off"),)),)),
    events.Quota((events.Limit("5h", 3.0, None),)), events.Commands((events.Command("a", "b"),)), events.Plan((("a", "pending"),)),
    events.Reported(1, 2, "a", "working"),
    events.Milestone("ninja: done", True, False),
]


def test_the_sample_has_every_event():
    assert {type(event) for event in _SAID} == set(_EVENTS)


@pytest.mark.parametrize("event", _SAID, ids=lambda event: type(event).__name__)
def test_every_event_comes_back(event):
    assert door_module.event_of(type(event).__name__, json.loads(json.dumps(event_data(event)))) == event


def test_the_whole_diff_is_one_call(opened):
    _rig, _door, client, window = opened  # noqa: F811
    root = window["core"].workspace.root
    for number in range(3):
        (root / f"new{number}.txt").write_text("x\n" * 10)
    whole = client().call("whole_diff")
    assert all(f"+++ b/new{number}.txt" in whole for number in range(3))
    assert "more files" in client().call("whole_diff", most_files=1) and "cut here" in client().call("whole_diff", most_characters=50)


def test_a_door_that_gets_no_file_descriptor_waits_a_little(opened):
    _rig, door, client, _window = opened
    real, tries = door._listener, []

    class Refusing:
        def accept(self):
            tries.append(1)
            raise OSError(errno.EMFILE, "Too many open files")

    door._listener = Refusing()
    client()  # ends the wait that goes on
    time.sleep(0.5)
    door._listener = real
    assert 1 <= len(tries) <= 10
    assert client().call("add", a=1, b=2) == 3
