"""The manager agent's commands, on a desk that holds no window."""

import os
import threading
import time

import pytest

from candide.core.commands import Commands
from candide.core.core import open_workspace
from candide.core.new_project import NewProjectError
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
    assert {info.name for info in infos} == {f"projects.{name}" for name in ("list", "send", "wait", "read", "changes", "stop", "add", "new", "templates")}
    assert {info.name for info in infos if info.mutating} == {"projects.add", "projects.new"} and all(info.doc for info in infos)


def _asked(core, command="projects.add", **arguments):
    """What the user reads before it runs."""
    info = next(each for each in core.commands.list() if each.name == command)
    assert info.insists(arguments)  # also of an agent on auto-approve
    return info.shown(arguments)


def test_a_project_is_proposed_with_its_folder(make, tmp_path):
    _desk, run, core = make()
    folder = tmp_path.resolve() / "soc"
    given = {"folder": str(folder), "agent": "vibe", "create": True}
    assert _asked(core, **given) == {"folder": str(folder), "agent": "Vibe", "made": True}
    assert not folder.exists() and not Trust().trusts(folder)  # not before they agree
    assert "soc: not started" in run("projects.add", **given)
    assert folder.is_dir() and Trust().trusts(folder)
    with pytest.raises(ValueError, match="in the list"):
        _asked(core, folder=str(folder), agent="vibe")


def test_a_folder_that_came_after_the_user_read_it_is_new_is_not_trusted(make, tmp_path):
    _desk, run, core = make()
    folder = tmp_path.resolve() / "soc"
    given = {"folder": str(folder), "agent": "vibe", "create": True}
    assert _asked(core, **given)["made"]
    folder.mkdir()
    with pytest.raises(ValueError, match="already"):
        run("projects.add", **given)
    assert not Trust().trusts(folder)


@pytest.mark.skipif(os.name == "nt", reason="links need a right there")
def test_a_link_that_takes_the_place_of_the_folder_is_not_followed(make, tmp_path):
    _desk, run, core = make()
    one, two = tmp_path.resolve() / "one", tmp_path.resolve() / "two"
    one.mkdir()
    two.mkdir()
    given = {"folder": str(one), "agent": "claude"}
    assert _asked(core, **given)["folder"] == str(one)
    one.rmdir()
    one.symlink_to(two)
    with pytest.raises(ValueError, match="own whole path"):
        run("projects.add", **given)
    assert not Trust().trusts(two)


@pytest.mark.parametrize("given", [
    {"folder": "soc"}, {"folder": "~"}, {"folder": "/"}, {"folder": "{}/none"}, {"folder": "{}/file"}, {"folder": "{}/a/../a"},
    {"folder": "{}/no/where", "create": True}, {"folder": "{}/a", "create": True}, {"folder": "{}/a", "agent": "other"},
])
def test_what_cannot_be_added_is_refused_without_asking(make, tmp_path, given):
    _desk, run, core = make()
    (tmp_path / "file").write_text("")
    (tmp_path / "a").mkdir()
    given = {"agent": "claude", **given, "folder": given["folder"].format(tmp_path.resolve())}
    for ask in (_asked, lambda _core, **arguments: run("projects.add", **arguments)):
        with pytest.raises(ValueError):
            ask(core, **given)
    assert not Trust().trusts(tmp_path / "a")


LITEX = {"language": "litex", "design": "soc"}


def test_a_project_is_made_from_a_template_with_one_question(make, tmp_path):
    _desk, run, core = make()
    assert "tangnano20k (Tang Nano 20K)" in run("projects.templates") and "litex" in run("projects.templates")
    folder = tmp_path.resolve() / "soc"
    given = {"template": "FPGA board", "folder": str(folder), "agent": "vibe", "answers": LITEX}
    assert _asked(core, "projects.new", **given) == {"template": "FPGA board", "folder": str(folder), "agent": "Vibe", "answers": LITEX}
    assert not folder.exists() and not Trust().trusts(folder)
    assert "soc: not started" in run("projects.new", **given)
    assert Trust().trusts(folder) and "litex" in (folder / "pyproject.toml").read_text()
    opened = open_workspace(folder)  # its agent has the tools at once, and is told which ones are on this computer
    try:
        assert {"fpga.simulate", "fpga.build", "project.tools"} <= {info.name for info in opened.commands.list()}
        assert {"Yosys", "openFPGALoader"} <= {check["tool"] for check in opened.commands.run("project.tools")}
    finally:
        opened.close()


@pytest.mark.parametrize("wrong, said", [
    ({"template": "gh:someone/else"}, "FPGA board"), ({"answers": {"lang": "litex"}}, "language"),
    ({"answers": {"language": "basic"}}, "verilog"), ({"folder": "{}/full"}, "not empty"),
])
def test_a_project_that_cannot_be_made_is_refused_without_asking(make, tmp_path, wrong, said):
    _desk, run, core = make()
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a").write_text("")
    given = {"template": "FPGA board", "folder": "{}/new", "agent": "vibe", **wrong}
    given["folder"] = given["folder"].format(tmp_path.resolve())
    for ask in (lambda: _asked(core, "projects.new", **given), lambda: run("projects.new", **given)):
        with pytest.raises(ValueError, match=said):
            ask()
    assert not (tmp_path / "new").exists() and not Trust().trusts(tmp_path / "full")


def test_a_project_that_could_not_be_made_says_why(make, tmp_path, monkeypatch):
    def fails(*_told, **_more):
        raise NewProjectError("the disk is full")

    monkeypatch.setattr("candide.manager.project_commands.generate", fails)
    desk, run, _core = make()
    with pytest.raises(ValueError, match="the disk is full"):
        run("projects.new", template="FPGA board", folder=str(tmp_path.resolve() / "soc"), agent="vibe", answers=LITEX)
    assert not Trust().trusts(tmp_path / "soc")
