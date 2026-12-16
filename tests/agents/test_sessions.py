import asyncio
import os
import pathlib
import subprocess
import sys
import threading
import time

import httpx2
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from candide.agents.events import MessageChunk, Notice, SessionEnded, TurnEnded
from candide.agents.sessions import Running, Sessions
from candide.agents.worktree import AgentWorktree
from candide.core.agents import AgentSpec
from candide.core.core import open_workspace
from candide.core.trust import Trust

pytestmark = pytest.mark.timeout(30)

FAKE_AGENT = pathlib.Path(__file__).with_name("fake_agent.py")
FAKE_SPEC = AgentSpec(name="fake", title="Fake", command=(sys.executable, str(FAKE_AGENT)))


def wait_for(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


def _pid_gone(process):
    try:
        os.kill(process.pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def _git(root, *args):
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def _repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "a.txt").write_text("one\ntwo\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "first")
    return root


def _call(url, token, tool, arguments):
    async def run():
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx2.AsyncClient(headers=headers) as http:
            async with streamable_http_client(url, http_client=http) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await session.call_tool(tool, arguments)

    return asyncio.run(run())


def _text(result):
    return "\n".join(
        block.text for block in result.content if getattr(block, "text", None)
    )


class Rig:
    def __init__(self, core, ask=None, agents=None, on_event=None):
        self.core = core
        self.events = []
        self.asked = []
        self.default_ask = ask is None
        self.ask = ask or self._default_ask

        def receive(session_id, event):
            self.events.append((session_id, event))
            if on_event is not None:
                on_event(session_id, event)

        self.sessions = Sessions(
            core, receive, self.ask, agents=agents or [FAKE_SPEC]
        )

    def _default_ask(self, session_id, command, arguments, answer):
        self.asked.append((session_id, command, arguments))
        answer(True)

    def wait_event(self, session_id, kind, count=1, seconds=10.0):
        def found():
            matches = [
                event
                for event_sid, event in self.events
                if event_sid == session_id and isinstance(event, kind)
            ]
            return matches[count - 1] if len(matches) >= count else None

        wait_for(lambda: found() is not None, seconds)
        return found()

    def text(self, session_id):
        return "".join(
            event.text
            for event_sid, event in self.events
            if event_sid == session_id and isinstance(event, MessageChunk)
        )


@pytest.fixture
def window(tmp_path):
    root = _repo(tmp_path)
    Trust().trust(root)
    core = open_workspace(root)
    called = []

    def hello():
        """Say hello."""
        return "hello from candide"

    def delete(path: str) -> None:
        called.append(path)

    core.commands.command("demo.hello")(hello)
    core.commands.command("demo.delete", mutating=True)(delete)
    rigs = []

    def make(ask=None, agents=None, on_event=None):
        rig = Rig(core, ask=ask, agents=agents, on_event=on_event)
        rigs.append(rig)
        return rig

    yield {"core": core, "called": called, "make": make}
    for rig in rigs:
        rig.sessions.close()
    core.close()


def test_folder_session_uses_the_window_core_and_its_tools(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)

    assert isinstance(running, Running) and running.id == session_id
    assert running.place == "folder" and running.worktree is None
    assert running.core is window["core"]
    assert running.mcp_url.endswith("/mcp")
    result = _call(
        running.mcp_url, rig.sessions._tokens[session_id], "demo.hello", {}
    )
    assert _text(result) == "hello from candide"
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    assert rig.text(session_id).split("\nmcp:")[0].endswith("\n\nhello")


def test_worktree_session_builds_in_its_worktree(window, monkeypatch):
    import candide.agents.sessions as sessions_module

    real_open = sessions_module.open_workspace

    def opening(path):
        opened = real_open(path)
        opened.commands.command("demo.where")(
            lambda: str(opened.workspace.root)
        )
        return opened

    monkeypatch.setattr(sessions_module, "open_workspace", opening)
    rig = window["make"]()
    folder_id = rig.sessions.open("fake", "folder", False)
    worktree_id = rig.sessions.open("fake", "worktree", False)
    folder = rig.sessions.get(folder_id)
    worktree = rig.sessions.get(worktree_id)

    assert worktree.place == "worktree" and worktree.worktree is not None
    assert worktree.core is not window["core"]
    assert worktree.core.workspace.root == worktree.worktree.path
    assert worktree.mcp_url != folder.mcp_url
    result = _call(
        worktree.mcp_url, rig.sessions._tokens[worktree_id], "demo.where", {}
    )
    assert str(worktree.worktree.path) in _text(result)


def test_second_session_defaults_to_worktree(window):
    rig = window["make"]()
    assert rig.sessions.default_place() == "folder"
    rig.sessions.open("fake", "folder", False)
    assert rig.sessions.default_place() == "worktree"


def test_untrusted_folder_refuses(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    core = open_workspace(plain)
    try:
        sessions = Sessions(
            core, lambda *_: None, lambda *_: True, agents=[FAKE_SPEC]
        )
        with pytest.raises(PermissionError):
            sessions.open("fake", "folder", False)
    finally:
        core.close()


def test_missing_agent_ends_with_a_message(window):
    missing = AgentSpec(
        name="missing", title="Missing", command=("candide-no-such-agent",)
    )
    rig = window["make"](agents=[missing])
    session_id = rig.sessions.open("missing", "folder", False)

    ended = rig.wait_event(session_id, SessionEnded)
    assert "missing" in ended.message or "not installed" in ended.message


def test_mutating_tool_asks_unless_auto(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    token = rig.sessions._tokens[session_id]

    _call(running.mcp_url, token, "demo.delete", {"path": "a.py"})
    assert rig.asked == [(session_id, "demo.delete", {"path": "a.py"})]
    assert window["called"] == ["a.py"]

    rig.sessions.set_auto(session_id, True)
    _call(running.mcp_url, token, "demo.delete", {"path": "b.txt"})
    assert len(rig.asked) == 1
    assert window["called"] == ["a.py", "b.txt"]
    notice = rig.wait_event(session_id, Notice)
    assert "auto-approved demo.delete" in notice.text


def test_close_releases_pending_approvals(window):
    answers = []

    def ask(session_id, command, arguments, answer):
        answers.append(answer)

    rig = window["make"](ask=ask)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    process = running.session._process
    token = rig.sessions._tokens[session_id]
    results = []

    def call():
        results.append(_call(running.mcp_url, token, "demo.delete", {"path": "a.py"}))

    worker = threading.Thread(target=call)
    worker.start()
    wait_for(lambda: answers)

    rig.sessions.close()
    answers[0](True)
    worker.join(5)

    assert not worker.is_alive()
    assert _text(results[0]) == "refused by the user"
    assert window["called"] == []
    wait_for(lambda: process.returncode is not None and _pid_gone(process))


def test_leftovers_survive_close(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "worktree", False)
    running = rig.sessions.get(session_id)
    wt = running.worktree
    assert isinstance(wt, AgentWorktree)
    (wt.path / "new.txt").write_text("hello\n")

    rig.sessions.close()

    assert wt.path.exists()
    assert rig.sessions.leftovers() == [wt]
    fresh = Sessions(
        window["core"], lambda *_: None, lambda *_: True, agents=[FAKE_SPEC]
    )
    assert fresh.leftovers() == [wt]
    fresh.close()
