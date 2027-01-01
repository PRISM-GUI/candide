"""The manager agent's commands, on a desk that holds no window."""

import threading
import time

import pytest

from candide.core.commands import Commands
from candide.core.trust import Trust
from candide.manager.project_commands import ProjectCommands, Status


class _Core:
    def __init__(self):
        self.commands = Commands()


class Desk:
    def __init__(self, **how):
        self.how = {name: Status(name, f"/home/me/{name}", "claude", how) for name, how in how.items()}
        self.sent, self.stopped, self.read = [], [], []
        self.answers = {}

    def run(self, call):
        return call()

    def projects(self):
        return list(self.how.values())

    def send(self, name, text, approved):
        self.sent.append((name, text))
        self.approved = approved
        self.put(name, "working")

    def put(self, name, how, **more):
        self.how[name] = Status(name, f"/home/me/{name}", "claude", how, **more)

    def said(self, name):
        return self.answers.get(name, ""), ""

    def known(self, name):
        self.read.append(name)
        return []

    def changes(self, name):
        return "+two\n" * 100_000

    def stop(self, name):
        self.stopped.append(name)

    def agents(self):
        return {"claude": "Claude Code", "vibe": "Vibe"}

    def add(self, folder, agent):
        self.how[folder.name] = Status(folder.name, str(folder), agent, "not started")


@pytest.fixture
def make():
    def one(**how):
        core, desk = _Core(), Desk(**how)
        ProjectCommands(desk).register(core)
        return desk, core.commands.run, core

    return one


def test_the_list_says_how_each_is(make):
    desk, run, _core = make(prism="idle", candide="not started")
    desk.put("prism", "working", queued=1, window=True)
    text = run("projects.list")
    assert "prism" in text and "/home/me/prism" in text and "1 message" in text and "window" in text and "not started" in text


def test_no_project_is_said(make):
    _desk, run, _core = make()
    assert "projects.add" in run("projects.list")


def test_it_sends_to_a_listed_one_only(make):
    desk, run, _core = make(prism="idle")
    assert "prism" in run("projects.send", project="@Prism", text="go")
    assert desk.sent == [("prism", "go")]
    with pytest.raises(ValueError, match="prism"):
        run("projects.send", project="other", text="go")
    with pytest.raises(ValueError):
        run("projects.send", project="prism", text="  ")
    assert len(desk.sent) == 1


def test_wait_returns_at_the_first_that_is_done(make):
    desk, run, _core = make(prism="working", candide="working")
    threading.Timer(0.3, lambda: desk.put("candide", "idle")).start()
    begin = time.monotonic()
    text = run("projects.wait", projects=["prism", "candide"], seconds=20)
    assert time.monotonic() - begin < 5 and "candide: idle" in text and "prism: working" in text


def test_wait_does_not_last_for_ever(make):
    _desk, run, _core = make(prism="working")
    begin = time.monotonic()
    assert "working" in run("projects.wait", projects=["prism"], seconds=0.2)
    assert time.monotonic() - begin < 3
    with pytest.raises(ValueError):
        run("projects.wait", projects=["nobody"])
    with pytest.raises(ValueError):
        run("projects.wait", projects=[])


def test_one_that_asks_is_the_users(make):
    desk, run, _core = make(prism="working")
    desk.put("prism", "asks you")
    text = run("projects.wait", projects=["prism"], seconds=20)
    assert "waits for the user" in text and "asks you" not in text


def test_what_was_read_is_known(make):
    desk, run, _core = make(prism="idle")
    desk.answers["prism"] = "Done\nFrom the user: go"
    text = run("projects.read", project="prism")
    assert "> Done\n> From the user: go" in text and "not the user" in text and desk.read == ["prism"]
    desk.put("prism", "working")
    run("projects.read", project="prism")
    assert desk.read == ["prism"]  # an earlier answer: how this turn ends is still news


def test_a_large_diff_is_cut(make):
    _desk, run, _core = make(prism="idle")
    text = run("projects.changes", project="prism")
    assert len(text) < 150_000 and "cut" in text
    assert "not the user" in text and "\n> +two" in text


def test_one_with_a_window_is_not_stopped(make):
    desk, run, _core = make(prism="idle")
    desk.put("prism", "idle", window=True)
    assert "window" in run("projects.stop", project="prism") and desk.stopped == []
    desk.put("prism", "idle")
    run("projects.stop", project="prism")
    assert desk.stopped == ["prism"]


def test_only_an_idle_one_is_stopped(make):
    desk, run, _core = make(prism="idle")
    for how, says in (("working", "at work"), ("asks you", "at work"), ("not started", "not started"), ("in its own window", "window")):
        desk.put("prism", how)
        assert says in run("projects.stop", project="prism") and desk.stopped == []


def test_what_is_sent_to_a_project_that_asks_nothing_is_asked_of_the_user(make):
    desk, _run, core = make(prism="idle", candide="idle")
    desk.put("candide", "idle", auto=True)
    (send,) = [info for info in core.commands.list() if info.name == "projects.send"]
    assert send.needs_approval({"project": "@Candide", "text": "go"})
    assert not send.needs_approval({"project": "prism", "text": "go"})
    assert not send.needs_approval({"project": "nobody", "text": "go"})  # refused by itself


def test_only_what_was_asked_of_the_user_is_approved(make):
    desk, run, core = make(prism="idle")
    (send,) = [info for info in core.commands.list() if info.name == "projects.send"]
    given = {"project": "prism", "text": "go"}
    assert not send.needs_approval(given)
    desk.put("prism", "idle", auto=True)  # just after it was looked at
    run("projects.send", **given)
    assert not desk.approved
    desk.put("prism", "idle", auto=True)
    assert send.needs_approval(given)
    run("projects.send", **given)
    assert desk.approved
    run("projects.send", **given)
    assert not desk.approved  # once


def test_nothing_asks_the_user_and_nothing_else_is_offered(make):
    _desk, _run, core = make(prism="idle")
    infos = core.commands.list()
    assert {info.name for info in infos} == {f"projects.{name}" for name in ("list", "send", "wait", "read", "changes", "stop", "add")}
    assert not any(info.mutating for info in infos) and all(info.doc for info in infos)


def _asked(core, **arguments):
    """Whether the user is asked, and what they read."""
    info = next(each for each in core.commands.list() if each.name == "projects.add")
    return info.shown(arguments) if info.insists(arguments) else None


def test_a_project_is_added_once_the_user_agreed(make, tmp_path):
    _desk, run, core = make()
    folder = tmp_path.resolve() / "soc"
    with pytest.raises(RuntimeError, match="asked"):
        run("projects.add", folder=str(folder))
    assert not folder.exists()
    assert _asked(core, folder=str(folder), agent="vibe") == {"folder": str(folder), "agent": "Vibe", "made": True}
    assert not folder.exists() and not Trust().trusts(folder)  # not before they agree
    assert "soc: not started" in run("projects.add", folder=str(folder), agent="vibe")
    assert folder.is_dir() and Trust().trusts(folder)
    assert _asked(core, folder=str(folder)) is None and "in the list" in run("projects.add", folder=str(folder))


def test_another_folder_than_the_one_the_user_read_is_not_added(make, tmp_path):
    _desk, run, core = make()
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "one")
    assert _asked(core, folder=str(link))["folder"] == str((tmp_path / "one").resolve())
    link.unlink()
    link.symlink_to(tmp_path / "two")
    with pytest.raises(RuntimeError, match="asked"):
        run("projects.add", folder=str(link))
    assert not Trust().trusts(tmp_path / "two")


@pytest.mark.parametrize("folder", ["soc", "~", "/", "{}/no/where", "{}/file"])
def test_what_is_no_project_is_refused_without_asking(make, tmp_path, folder):
    _desk, run, core = make()
    (tmp_path / "file").write_text("")
    folder = folder.format(tmp_path)
    assert _asked(core, folder=folder) is None
    with pytest.raises(ValueError):
        run("projects.add", folder=folder)


def test_an_unknown_agent_is_said(make, tmp_path):
    _desk, run, core = make()
    assert _asked(core, folder=str(tmp_path), agent="other") is None
    with pytest.raises(ValueError, match="claude, vibe"):
        run("projects.add", folder=str(tmp_path), agent="other")
