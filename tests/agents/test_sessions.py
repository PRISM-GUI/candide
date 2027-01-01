import asyncio
import os
import pathlib
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx2
import pytest
from conftest import process_alive
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from candide.agents import sessions, worktree
from candide.agents.events import Answered, ApprovalAsk, MessageChunk, Milestone, Notice, Prompted, SessionEnded, ToolCall, TurnEnded
from candide.agents.conversation import Waiting
from candide.agents.sessions import Running, Sessions
from candide.agents.worktree import AgentWorktree
from candide.core.agents import AgentMissing, AgentSpec
from candide.core.tools import InstallError
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.agents import activate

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
    return not process_alive(process.pid)


def _git(root, *args):
    return subprocess.run(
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



def _answer_or_closed(url, token, command, arguments):
    """The tool's answer, or "connection closed": stopping a session may close its server
    before the refusal reaches the caller, and the caller is gone by then anyway."""
    try:
        return _text(_call(url, token, command, arguments))
    except Exception:
        return "connection closed"

def _text(result):
    return "\n".join(
        block.text for block in result.content if getattr(block, "text", None)
    )


def _mcp_down(url, token):
    try:
        _call(url, token, "demo.hello", {})
    except Exception:
        return True
    return False


class Rig:
    def __init__(self, core, ask=None, agents=None, on_event=None, **sessions_kwargs):
        self.core = core
        self.events = []
        self.asked = []
        self.default_ask = ask is None
        self.ask = ask or self._default_ask

        def receive(session_id, event):
            self.events.append((session_id, event))
            if isinstance(event, ApprovalAsk):
                self.ask(
                    session_id, event.command, event.arguments,
                    lambda allowed: self.sessions.decide(session_id, event.id, allowed),
                )
            if on_event is not None:
                on_event(session_id, event)

        self.sessions = Sessions(
            core, receive, agents=agents or [FAKE_SPEC], **sessions_kwargs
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

    def make(ask=None, agents=None, on_event=None, **sessions_kwargs):
        rig = Rig(core, ask=ask, agents=agents, on_event=on_event, **sessions_kwargs)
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
    assert rig.text(session_id).split("\nmcp:")[0].endswith("\n\nThe user's first message:\nhello")


@pytest.mark.parametrize("files", [[], ["a.py"]])
def test_an_agent_in_an_empty_folder_is_told_so(window, monkeypatch, files):
    told = []
    monkeypatch.setattr("candide.agents.sessions.preamble", lambda *_about, **how: told.append(how) or "")
    monkeypatch.setattr(window["core"].workspace, "files", lambda: files)
    window["make"]().sessions.open("fake", "folder", False)
    assert told[0]["empty"] is not bool(files)


def test_worktree_session_builds_in_its_worktree(window, monkeypatch):
    import candide.agents.sessions as sessions_module

    real_open = sessions_module.open_workspace

    def opening(path, **told):
        opened = real_open(path, **told)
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
    assert worktree.core.host is window["core"]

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
            core, agents=[FAKE_SPEC]
        )
        with pytest.raises(PermissionError):
            sessions.open("fake", "folder", False)
    finally:
        core.close()


def test_missing_agent_ends_with_a_message(window):
    missing = AgentSpec(
        name="missing", title="Missing", command=("candide-no-such-agent",)
    )
    seen = []

    def register_first(session_id, event):
        if isinstance(event, SessionEnded):
            seen.append(rig.sessions.get(session_id).ended)

    rig = window["make"](agents=[missing], on_event=register_first)
    session_id = rig.sessions.open("missing", "folder", False)

    ended = rig.wait_event(session_id, SessionEnded)
    assert "missing" in ended.message or "not installed" in ended.message
    assert seen == [True]
    assert rig.sessions.get(session_id).ended is True
    assert rig.sessions.get(session_id).session is None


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
    wait_for(
        lambda: any(
            session == session_id
            and isinstance(event, Notice)
            and "auto-approved demo.delete" in event.text
            for session, event in rig.events
        )
    )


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
        results.append(_answer_or_closed(running.mcp_url, token, "demo.delete", {"path": "a.py"}))

    worker = threading.Thread(target=call)
    worker.start()
    wait_for(lambda: answers)

    rig.sessions.close()
    answers[0](True)
    worker.join(5)

    assert not worker.is_alive()
    assert results[0] in ("refused: the session ended", "connection closed")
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
        window["core"],
        agents=[FAKE_SPEC],
    )
    assert fresh.leftovers() == [wt]
    fresh.close()


def test_session_ending_by_itself_releases_its_resources(window):
    answers = []

    def ask(session_id, command, arguments, answer):
        answers.append(answer)

    rig = window["make"](ask=ask)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    url, token = running.mcp_url, rig.sessions._tokens[session_id]
    process = running.session._process
    results = []

    def call():
        results.append(_answer_or_closed(url, token, "demo.delete", {"path": "a.py"}))

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    wait_for(lambda: answers)
    running.session.prompt("die")
    ended = rig.wait_event(session_id, SessionEnded)
    assert "exit" in ended.message.lower()
    worker.join(5)

    assert not worker.is_alive()
    assert results[0] in ("refused: the session ended", "connection closed")
    wait_for(lambda: _mcp_down(url, token))
    wait_for(lambda: process.returncode is not None and _pid_gone(process))
    assert rig.sessions.get(session_id).ended is True
    assert rig.sessions.default_place() == "folder"
    assert window["called"] == []


def test_close_during_a_slow_open_leaves_nothing_running(window, monkeypatch):
    import candide.agents.session as session_module
    import candide.agents.sessions as sessions_module
    from candide import mcp_server

    started = threading.Event()
    release = threading.Event()
    real_open = sessions_module.open_workspace
    real_start = mcp_server.start_mcp
    real_session = session_module.AgentSession
    servers = []
    created_sessions = []

    def slow_open(path, **told):
        started.set()
        release.wait(10)
        return real_open(path, **told)

    def recording_start(core, **how):
        url, token = real_start(core, **how)
        servers.append((url, token))
        return url, token

    class RecordingSession(real_session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.started_flag = False
            created_sessions.append(self)

        def start(self):
            self.started_flag = True
            super().start()

    monkeypatch.setattr(sessions_module, "open_workspace", slow_open)
    monkeypatch.setattr(mcp_server, "start_mcp", recording_start)
    monkeypatch.setattr(session_module, "AgentSession", RecordingSession)
    rig = window["make"]()
    errors = []

    def opening():
        try:
            rig.sessions.open("fake", "worktree", False)
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=opening, daemon=True)
    worker.start()
    assert started.wait(5)
    rig.sessions.close()
    release.set()
    worker.join(10)

    assert not worker.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], RuntimeError)
    assert all(not session.started_flag for session in created_sessions)
    assert all(_mcp_down(url, token) for url, token in servers)
    assert rig.sessions.leftovers() == []
    with pytest.raises(RuntimeError):
        rig.sessions.open("fake", "folder", False)


def test_worktree_core_failure_leaves_the_window_core_open(window, monkeypatch):
    import candide.agents.sessions as sessions_module

    def failing(path, **told):
        raise RuntimeError("worktree core failed")

    monkeypatch.setattr(sessions_module, "open_workspace", failing)
    rig = window["make"]()
    with pytest.raises(RuntimeError):
        rig.sessions.open("fake", "worktree", False)

    assert window["core"].facts.query("select 1 as n") == [{"n": 1}]
    assert rig.sessions.leftovers() == []
    root = window["core"].workspace.root
    assert _git(root, "branch", "--list", "agent/*").stdout.strip() == ""


def test_stop_marks_the_session_ended_and_releases_resources(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    process = running.session._process
    url, token = running.mcp_url, rig.sessions._tokens[session_id]

    rig.sessions.stop(session_id)

    assert rig.sessions.get(session_id).ended is True
    wait_for(lambda: process.returncode is not None and _pid_gone(process))
    wait_for(lambda: _mcp_down(url, token))
    rig.sessions.stop(session_id)


def test_discard_stops_and_removes_the_worktree(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "worktree", False)
    running = rig.sessions.get(session_id)
    wt = running.worktree
    assert wt is not None
    wait_for(lambda: running.session._process is not None)
    process = running.session._process

    ok, message = rig.sessions.discard(session_id)

    assert ok, message
    assert not wt.path.exists()
    wait_for(lambda: process.returncode is not None and _pid_gone(process))
    assert rig.sessions.get(session_id).ended is True
    assert rig.sessions.leftovers() == []
    root = window["core"].workspace.root
    assert _git(root, "branch", "--list", wt.branch).stdout.strip() == ""


def test_discard_leftover_removes_folder_and_branch(window):
    root = window["core"].workspace.root
    wt = worktree.create(root, "claude")
    (wt.path / "x.txt").write_text("x\n")
    rig = window["make"]()

    ok, message = rig.sessions.discard_leftover(wt)

    assert ok, message
    assert not wt.path.exists()
    assert _git(root, "branch", "--list", wt.branch).stdout.strip() == ""
    assert rig.sessions.leftovers() == []


def test_connect_replaces_the_listener(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    seen = []
    asked = []

    def on_event(sid, event):
        seen.append((sid, event))
        if isinstance(event, ApprovalAsk):
            asked.append((sid, event.command, event.arguments))
            rig.sessions.decide(sid, event.id, True)

    rig.sessions.connect(on_event)
    running.session.prompt("hello")
    wait_for(lambda: any(isinstance(event, TurnEnded) for _, event in seen))
    assert any(
        isinstance(event, MessageChunk) and event.text.endswith("\n\nThe user's first message:\nhello\n")
        for _, event in seen
    )
    assert rig.events == []
    _call(running.mcp_url, rig.sessions._tokens[session_id], "demo.delete", {"path": "a.py"})
    assert asked == [(session_id, "demo.delete", {"path": "a.py"})]
    assert rig.asked == []
    assert window["called"] == ["a.py"]


def test_worktree_session_does_not_add_a_trust_entry(window):
    before = Trust().file.read_text()
    rig = window["make"]()

    session_id = rig.sessions.open("fake", "worktree", False)

    assert rig.sessions.get(session_id).worktree is not None
    assert Trust().file.read_text() == before


def test_user_allow_and_deny_emit_notices(window):
    allow_rig = window["make"](
        ask=lambda sid, command, arguments, answer: answer(True)
    )
    allow_id = allow_rig.sessions.open("fake", "folder", False)
    allow_running = allow_rig.sessions.get(allow_id)
    _call(
        allow_running.mcp_url,
        allow_rig.sessions._tokens[allow_id],
        "demo.delete",
        {"path": "a.py"},
    )
    notice = allow_rig.wait_event(allow_id, Notice)
    assert "allowed demo.delete" in notice.text
    assert window["called"] == ["a.py"]

    deny_rig = window["make"](
        ask=lambda sid, command, arguments, answer: answer(False)
    )
    deny_id = deny_rig.sessions.open("fake", "folder", False)
    deny_running = deny_rig.sessions.get(deny_id)
    result = _call(
        deny_running.mcp_url,
        deny_rig.sessions._tokens[deny_id],
        "demo.delete",
        {"path": "b.txt"},
    )
    notice = deny_rig.wait_event(deny_id, Notice)
    assert "denied demo.delete" in notice.text
    assert _text(result) == "refused by the user"
    assert "b.txt" not in window["called"]


def test_what_always_asks_is_never_approved_by_itself(window):
    """Neither in a session that approves by itself, nor when it is told to while the question waits."""
    written, answers = [], []
    window["core"].commands.command("demo.write_flash", always_asks=True)(lambda: written.append(1))
    rig = window["make"](ask=lambda _session, _command, _arguments, answer: answers.append(answer))
    session_id = rig.sessions.open("fake", "folder", True)
    running, results = rig.sessions.get(session_id), []
    token = rig.sessions._tokens[session_id]
    worker = threading.Thread(target=lambda: results.append(_call(running.mcp_url, token, "demo.write_flash", {})), daemon=True)
    worker.start()
    wait_for(lambda: answers)
    rig.sessions.set_auto(session_id, True)
    assert (written, worker.is_alive()) == ([], True)
    answers[0](False)
    worker.join(5)
    assert (written, _text(results[0])) == ([], "refused by the user")


def test_set_auto_answers_waiting_approvals(window):
    answers = []

    def ask(session_id, command, arguments, answer):
        answers.append(answer)

    rig = window["make"](ask=ask)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    results = []

    def call():
        results.append(
            _call(
                running.mcp_url,
                rig.sessions._tokens[session_id],
                "demo.delete",
                {"path": "a.py"},
            )
        )

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    wait_for(lambda: answers)

    rig.sessions.set_auto(session_id, True)
    worker.join(5)

    assert not worker.is_alive()
    assert window["called"] == ["a.py"]
    wait_for(
        lambda: any(
            isinstance(event, Answered) and event.text == "auto-approved"
            for session, event in rig.events
            if session == session_id
        )
    )


def test_stop_releases_pending_approval_as_session_ended(window):
    answers = []

    def ask(session_id, command, arguments, answer):
        answers.append(answer)

    rig = window["make"](ask=ask)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    results = []

    def call():
        results.append(
            _answer_or_closed(
                running.mcp_url,
                rig.sessions._tokens[session_id],
                "demo.delete",
                {"path": "a.py"},
            )
        )

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    wait_for(lambda: answers)

    rig.sessions.stop(session_id)
    worker.join(5)

    assert not worker.is_alive()
    assert results[0] in ("refused: the session ended", "connection closed")
    assert window["called"] == []
    answers[0](True)
    assert window["called"] == []


def test_core_agents_is_none_in_an_untrusted_folder(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    core = open_workspace(plain)
    try:
        assert core.agents is None
        assert activate(core) is None
        assert core.agents is None
    finally:
        core.close()


def test_agents_plugin_skips_worktree_cores(tmp_path):
    repo = _repo(tmp_path)
    Trust().trust(repo)
    wt = repo / ".candide" / "worktrees" / "fake-1"
    wt.mkdir(parents=True)
    core = SimpleNamespace(workspace=SimpleNamespace(root=wt), host=None)

    assert activate(core) is None


def test_leftovers_skips_a_registered_worktree_until_close(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "worktree", False)
    wt = rig.sessions.get(session_id).worktree
    assert wt is not None

    assert rig.sessions.leftovers() == []
    with pytest.raises(ValueError):
        rig.sessions.discard_leftover(wt)
    with pytest.raises(ValueError):
        rig.sessions.merge_leftover(wt)

    rig.sessions.close()

    assert rig.sessions.leftovers() == [wt]


def test_agent_ending_by_itself_stops_its_loop_thread(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)
    thread = running.session._thread
    assert thread is not None and thread.is_alive()

    running.session.prompt("die")
    rig.wait_event(session_id, SessionEnded)

    wait_for(lambda: not thread.is_alive())


def test_a_failing_listener_does_not_fail_an_approved_call(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)

    def broken_listener(session_id, event):
        if isinstance(event, ApprovalAsk):
            rig.sessions.decide(session_id, event.id, True)
        raise RuntimeError("listener broken")

    rig.sessions.connect(broken_listener)
    result = _call(
        running.mcp_url,
        rig.sessions._tokens[session_id],
        "demo.delete",
        {"path": "a.py"},
    )

    assert not result.is_error
    assert window["called"] == ["a.py"]


def test_agents_plugin_list_command_and_teardown(tmp_path, monkeypatch):
    import candide.agents.sessions as sessions_module

    repo = _repo(tmp_path)
    Trust().trust(repo)
    monkeypatch.setattr(sessions_module, "load_agents", lambda: [FAKE_SPEC])
    core = open_workspace(repo)
    sessions = core.agents
    assert isinstance(sessions, Sessions)
    assert core.commands.run("agents.list") == "no agent sessions"

    session_id = sessions.open("fake", "folder", False)
    running = sessions.get(session_id)
    running.session.prompt("die")
    wait_for(lambda: sessions.get(session_id).ended)
    listing = core.commands.run("agents.list")
    assert "fake" in listing and "ended" in listing

    wt_id = sessions.open("fake", "worktree", False)
    wt_running = sessions.get(wt_id)
    wait_for(lambda: wt_running.session._process is not None)
    process = wt_running.session._process
    core.close()

    assert core.agents is None
    wait_for(lambda: process.returncode is not None and _pid_gone(process))
    with pytest.raises(RuntimeError):
        sessions.open("fake", "folder", False)


NPM_SPEC = AgentSpec(
    name="fake", title="Fake", command=("{npm-bin}", "fake"), npm="fake-adapter"
)


def _installable(monkeypatch):
    """resolve_command: missing until the injected installer has run."""
    import candide.agents.sessions as sessions_module

    state = SimpleNamespace(installed=False, calls=0, active=0, most=0)

    def resolve(spec, outside):
        if state.installed:
            return [sys.executable, str(FAKE_AGENT)]
        return AgentMissing("not installed yet")

    def install(spec):
        state.active += 1
        state.most = max(state.most, state.active)
        time.sleep(0.2)
        state.calls += 1
        state.installed = True
        state.active -= 1

    monkeypatch.setattr(sessions_module, "resolve_command", resolve)
    monkeypatch.setattr("candide.agents.session.resolve_command", resolve)
    return state, install


def test_a_missing_adapter_is_installed_then_the_session_runs(window, monkeypatch):
    state, install = _installable(monkeypatch)
    rig = window["make"](agents=[NPM_SPEC], installer=install)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)

    notices = [e.text for sid, e in rig.events if isinstance(e, Notice)]
    assert any("Installing Fake" in text for text in notices)
    assert state.calls == 1 and not running.ended


def test_the_install_notice_is_replaced_once_the_adapter_is_installed(window, monkeypatch):
    _state, install = _installable(monkeypatch)
    rig = window["make"](agents=[NPM_SPEC], installer=install)
    session_id = rig.sessions.open("fake", "folder", False)

    install_notices = [e.text for sid, e in rig.events if isinstance(e, Notice) and e.key == "install"]
    assert install_notices == ["Installing Fake's adapter…", "Fake's adapter installed"]
    rig.sessions.stop(session_id)


def test_a_failed_install_ends_the_session_with_its_message(window, monkeypatch):
    _installable(monkeypatch)

    def failing(spec):
        raise InstallError("npm is offline")

    rig = window["make"](agents=[NPM_SPEC], installer=failing)
    session_id = rig.sessions.open("fake", "folder", False)

    assert "npm is offline" in rig.wait_event(session_id, SessionEnded).message
    assert rig.sessions.get(session_id).ended
    install_notices = [e.text for sid, e in rig.events if isinstance(e, Notice) and e.key == "install"]
    assert install_notices[-1] == "Fake's adapter did not install"


def _installed_of_another_version(monkeypatch):
    """The adapter is there, of a version Candide no longer asks for, until the installer runs."""
    state, install = _installable(monkeypatch)
    state.installed = True
    state.updated = False

    def update(spec):
        install(spec)
        state.updated = True

    monkeypatch.setattr("candide.core.npm.as_asked", lambda package: state.updated)
    return state, update


def test_an_adapter_of_another_version_than_candide_asks_for_is_installed_again(window, monkeypatch):
    state, update = _installed_of_another_version(monkeypatch)
    rig = window["make"](agents=[NPM_SPEC], installer=update)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)

    assert state.calls == 1 and not running.ended


def test_an_adapter_that_does_not_update_runs_as_it_is(window, monkeypatch):
    _installed_of_another_version(monkeypatch)

    def offline(spec):
        raise InstallError("npm is offline")

    rig = window["make"](agents=[NPM_SPEC], installer=offline)
    session_id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(session_id)
    running.session.prompt("hello")
    rig.wait_event(session_id, TurnEnded)

    install_notices = [e.text for sid, e in rig.events if isinstance(e, Notice) and e.key == "install"]
    assert install_notices[-1] == "Fake's adapter did not update: the one installed runs"
    assert not running.ended
    second = rig.sessions.open("fake", "folder", False)
    rig.sessions.get(second).session.prompt("again")
    rig.wait_event(second, TurnEnded)
    assert [sid for sid, e in rig.events if isinstance(e, Notice) and e.key == "install"].count(second) == 0  # not tried again


def test_two_sessions_never_install_at_once(window, monkeypatch):
    state, install = _installable(monkeypatch)
    rig = window["make"](agents=[NPM_SPEC], installer=install)
    threads = [
        threading.Thread(target=rig.sessions.open, args=("fake", "folder", False))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)

    assert state.most == 1 and state.calls == 1


def test_forgetting_a_worktree_session_leaves_its_worktree_as_a_leftover(window):
    rig = window["make"]()
    session_id = rig.sessions.open("fake", "worktree", False)
    wt = rig.sessions.get(session_id).worktree
    rig.sessions.forget(session_id)

    with pytest.raises(KeyError):
        rig.sessions.get(session_id)
    assert [item.path for item in rig.sessions.leftovers()] == [wt.path]


def test_a_worktree_session_of_a_subfolder_works_in_the_same_subfolder(tmp_path):
    root = _repo(tmp_path)
    (root / "sub").mkdir()
    (root / "sub" / "b.txt").write_text("b\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "sub")
    Trust().trust(root / "sub")
    core = open_workspace(root / "sub")
    rig = Rig(core)
    try:
        running = rig.sessions.get(rig.sessions.open("fake", "worktree", False))
        assert running.core.workspace.root == running.worktree.path / "sub"
        assert running.session._cwd == running.worktree.path / "sub"
        assert (running.session._cwd / "b.txt").exists()
    finally:
        rig.sessions.close()
        core.close()


def test_a_folder_session_reads_through_the_given_reader(window):
    rig = window["make"]()
    rig.sessions.connect(rig.sessions._on_event, lambda path: "UNSAVED")
    session_id = rig.sessions.open("fake", "folder", False)
    rig.sessions.get(session_id).session.prompt("read a.txt")
    rig.wait_event(session_id, TurnEnded)

    assert "read ok: UNSAVED" in rig.text(session_id)


def test_close_stops_the_sessions_in_parallel(window, monkeypatch):
    from candide.agents.session import AgentSession

    real_stop = AgentSession.stop

    together = threading.Barrier(3, timeout=20)  # broken unless the three stops run at once

    def slow_stop(self):
        together.wait()
        real_stop(self)

    rig = window["make"]()
    for _ in range(3):
        rig.sessions.open("fake", "folder", False)
    monkeypatch.setattr(AgentSession, "stop", slow_stop)
    rig.sessions.close()

    assert not together.broken


def _open_during_a_slow_install(window, monkeypatch, then):
    """Opens a session whose install takes a while; `then(rig, id)` runs meanwhile."""
    import candide.agents.sessions as sessions_module
    from candide.agents.session import AgentSession

    started = []
    real_start = AgentSession.start
    monkeypatch.setattr(AgentSession, "start", lambda self: (started.append(1), real_start(self)))
    state, install = _installable(monkeypatch)
    entered = threading.Event()

    def slow(spec):
        entered.set()
        time.sleep(0.8)
        install(spec)

    rig = window["make"](agents=[NPM_SPEC], installer=slow)
    opener = threading.Thread(target=rig.sessions.open, args=("fake", "folder", False))
    opener.start()
    entered.wait(5)
    wait_for(lambda: rig.sessions.running())
    session_id = rig.sessions.running()[0].id
    then(rig, session_id)
    opener.join(15)
    return rig, session_id, started


def test_stopping_during_the_install_never_starts_the_agent(window, monkeypatch):
    rig, session_id, started = _open_during_a_slow_install(
        window, monkeypatch, lambda rig, sid: rig.sessions.stop(sid)
    )

    assert started == []
    running = rig.sessions.get(session_id)
    assert running.ended and running.session is None


def test_forgetting_during_the_install_never_starts_the_agent(window, monkeypatch):
    rig, session_id, started = _open_during_a_slow_install(
        window, monkeypatch, lambda rig, sid: rig.sessions.forget(sid)
    )

    assert started == []
    with pytest.raises(KeyError):
        rig.sessions.get(session_id)


def test_any_install_exception_ends_the_session_with_its_message(window, monkeypatch):
    _installable(monkeypatch)

    def broken(spec):
        raise RuntimeError("disk full")

    rig = window["make"](agents=[NPM_SPEC], installer=broken)
    session_id = rig.sessions.open("fake", "folder", False)

    assert "disk full" in rig.wait_event(session_id, SessionEnded).message
    assert rig.sessions.get(session_id).ended


def test_events_during_a_connect_come_once_and_in_order(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    first = len(rig.sessions.get(id).talk.events())

    def talk():
        for number in range(2000):
            rig.sessions.note(id, str(number))

    thread = threading.Thread(target=talk)
    thread.start()
    told = []
    for _ in range(3):
        wait_for(lambda: len(rig.sessions.get(id).talk.events()) > first + 10)
        told = []
        rig.sessions.connect(lambda sid, event, told=told: told.append(event), past=lambda sid, event, told=told: told.append(event))
        time.sleep(0.005)
    thread.join(20)
    numbers = [int(event.text) for event in told if isinstance(event, Notice) and event.text.isdecimal()]
    assert numbers == list(range(2000))


def _delete(rig, id, results):
    running = rig.sessions.get(id)

    def call():
        results.append(_call(running.mcp_url, rig.sessions._tokens[id], "demo.delete", {"path": "a.py"}))

    thread = threading.Thread(target=call, daemon=True)
    thread.start()
    return thread


def test_an_approval_raised_with_no_window_waits_for_the_next(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.disconnect()
    results = []
    thread = _delete(rig, id, results)
    wait_for(lambda: rig.sessions.questions(id) == ["demo.delete"])
    asked = []
    rig.sessions.connect(lambda *_: None, past=lambda sid, event: asked.append(event) if isinstance(event, ApprovalAsk) else None)
    assert results == [] and [ask.command for ask in asked] == ["demo.delete"]
    rig.sessions.decide(id, asked[0].id, True)
    thread.join(5)
    assert window["called"] == ["a.py"]


def test_an_approval_answered_twice_counts_once(window):
    asked = []
    rig = window["make"](ask=lambda sid, command, arguments, answer: asked.append(answer))
    id = rig.sessions.open("fake", "folder", False)
    thread = _delete(rig, id, [])
    wait_for(lambda: asked)
    asked[0](False)
    asked[0](True)
    thread.join(5)
    assert window["called"] == []
    assert [event.text for _id, event in rig.events if isinstance(event, Answered)] == ["denied"]


def test_a_session_that_ended_with_no_window_still_replays(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.disconnect()
    rig.sessions.prompt(id, "hello")
    wait_for(lambda: not rig.sessions.is_busy(id))
    rig.sessions.stop(id)
    past = []
    rig.sessions.connect(lambda *_: None, past=lambda sid, event: past.append(event))
    kinds = [type(event) for event in past if not isinstance(event, Notice)]
    assert kinds[0] is Prompted and TurnEnded in kinds and SessionEnded in kinds


def test_a_message_submitted_while_the_agent_works_goes_after_its_turn(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    assert rig.sessions.submit(id, Waiting("one"))
    assert rig.sessions.submit(id, Waiting("two")) and rig.sessions.submit(id, Waiting("three"))
    assert rig.sessions.take_back(id).text == "three"
    rig.wait_event(id, TurnEnded, count=2)
    assert [event.text for _id, event in rig.events if isinstance(event, Prompted)] == ["one", "two"]
    assert rig.sessions.waiting(id) == ()


def test_a_message_waiting_after_a_cancelled_turn_is_not_sent(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("edit"))
    wait_for(lambda: rig.sessions.questions(id))
    rig.sessions.submit(id, Waiting("then this"))
    rig.sessions.cancel(id)
    assert rig.wait_event(id, TurnEnded).stop_reason == "cancelled"
    wait_for(lambda: not rig.sessions.is_busy(id))
    assert [message.text for message in rig.sessions.waiting(id)] == ["then this"]


def _tool_calls(rig):
    return [event for _id, event in rig.events if isinstance(event, ToolCall)]


def test_an_urgent_message_goes_between_two_tool_calls(window):
    """Seen on 2027-01-01: a correction of the user waited 22 minutes for the end of a turn."""
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("work"))
    wait_for(lambda: _tool_calls(rig))
    rig.sessions.submit(id, Waiting("later"))
    rig.sessions.submit(id, Waiting("not that way"), urgent=True)
    rig.wait_event(id, TurnEnded, count=3)
    told = [event for _id, event in rig.events if isinstance(event, (Prompted, TurnEnded))]
    assert [event.text for event in told if isinstance(event, Prompted)] == ["work", "not that way", "later"]
    assert [event.stop_reason for event in told if isinstance(event, TurnEnded)] == ["interrupted", "end_turn", "end_turn"]
    assert len(_tool_calls(rig)) % 2 == 0  # none was cut
    assert "echo: not that way\n\n(From Candide: your turn was stopped" in rig.text(id) and "echo: later\nmcp" in rig.text(id)


def test_an_urgent_message_waits_only_a_while_for_a_long_tool_call(window, monkeypatch):
    monkeypatch.setattr(sessions, "_LONG_TOOL_SECONDS", 0.3)
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("work long"))
    wait_for(lambda: _tool_calls(rig))
    rig.sessions.submit(id, Waiting("stop that"), urgent=True)
    assert rig.wait_event(id, TurnEnded).stop_reason == "interrupted"
    rig.wait_event(id, TurnEnded, count=2)
    assert len(_tool_calls(rig)) == 1


def test_an_urgent_message_does_not_go_over_a_question_but_the_users_word_does(window, monkeypatch):
    monkeypatch.setattr(sessions, "_LONG_TOOL_SECONDS", 0.1)
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("edit"))
    wait_for(lambda: rig.sessions.questions(id))
    rig.sessions.submit(id, Waiting("another way"), urgent=True)
    time.sleep(0.5)
    assert rig.sessions.questions(id) and [message.text for message in rig.sessions.waiting(id)] == ["another way"]
    rig.sessions.deliver_now(id)
    rig.wait_event(id, TurnEnded, count=2)
    assert "echo: another way" in rig.text(id) and not rig.sessions.questions(id)


def test_a_command_that_waited_for_the_user_is_not_run_after_its_turn_was_stopped(window):
    asked = []
    rig = window["make"](ask=lambda *about: asked.append(about))
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("work long"))
    wait_for(lambda: _tool_calls(rig))
    results = []
    caller = _delete(rig, id, results)
    wait_for(lambda: asked)
    rig.sessions.submit(id, Waiting("another way"))
    rig.sessions.deliver_now(id)
    caller.join(10)
    assert "stopped for a message" in _text(results[0]) and not rig.sessions.open_questions()
    asked[0][-1](True)  # the user's late answer does nothing


def test_an_urgent_message_taken_back_leaves_the_turn_alone(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("work long"))
    wait_for(lambda: _tool_calls(rig))
    rig.sessions.submit(id, Waiting("oh no"), urgent=True)
    assert rig.sessions.take_back(id).text == "oh no" and not rig.sessions.get(id).hurried


def test_a_message_held_after_a_stopped_turn_is_delivered_when_asked(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("edit"))
    wait_for(lambda: rig.sessions.questions(id))
    rig.sessions.submit(id, Waiting("then this"))
    rig.sessions.cancel(id)
    wait_for(lambda: not rig.sessions.is_busy(id))
    rig.sessions.deliver_now(id)
    rig.wait_event(id, TurnEnded, count=2)
    assert "echo: then this" in rig.text(id) and rig.sessions.waiting(id) == ()


def test_what_an_agent_runs_and_commits_moves_its_timeline(window):
    def build():
        window["core"].output.finish(window["core"].output.start("ninja"), "done in 1.0 s")
        return "built"

    window["core"].commands.command("demo.build")(build)
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    _call(rig.sessions.get(id).mcp_url, rig.sessions._tokens[id], "demo.build", {})
    assert rig.wait_event(id, Milestone).text == "ninja: done in 1.0 s"


def test_a_quiet_agent_is_reminded_in_a_tools_answer(window, monkeypatch):
    monkeypatch.setattr("candide.agents.milestones._QUIET_SECONDS", 0.0)
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    assert "nothing of your progress" in _text(_call(rig.sessions.get(id).mcp_url, rig.sessions._tokens[id], "demo.hello", {}))


def test_a_message_to_an_ended_session_is_refused_with_a_notice(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.stop(id)
    assert not rig.sessions.submit(id, Waiting("hello"))
    assert "not running" in rig.events[-1][1].text or "ended" in rig.events[-1][1].text


def test_messages_go_in_the_order_they_were_written_after_a_stopped_turn(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    rig.sessions.submit(id, Waiting("edit"))
    wait_for(lambda: rig.sessions.questions(id))
    rig.sessions.submit(id, Waiting("older"))
    rig.sessions.cancel(id)
    wait_for(lambda: not rig.sessions.is_busy(id))
    rig.sessions.submit(id, Waiting("newer"))
    wait_for(lambda: rig.sessions.waiting(id) == () and not rig.sessions.is_busy(id))
    assert [event.text for _id, event in rig.events if isinstance(event, Prompted)] == ["edit", "older", "newer"]


def test_nothing_slips_in_before_the_message_that_waits(window):
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    busy = []
    late = []

    def at_the_end(sid, event):
        if isinstance(event, TurnEnded) and not late:
            busy.append(rig.sessions.is_busy(id))
            late.append(rig.sessions.submit(id, Waiting("late")))

    rig.sessions.observe(at_the_end)
    rig.sessions.submit(id, Waiting("one"))
    rig.sessions.submit(id, Waiting("two"))
    rig.wait_event(id, TurnEnded, count=3)
    assert busy == [True] and late == [True]
    assert [event.text for _id, event in rig.events if isinstance(event, Prompted)] == ["one", "two", "late"]


def test_an_approval_is_told_before_its_answer_whatever_happens_meanwhile(window):
    rig = window["make"](ask=lambda *_: None)
    id = rig.sessions.open("fake", "folder", False)
    tell, switch = rig.sessions._tell, []

    def slow_tell(sid, event):
        if isinstance(event, ApprovalAsk):
            switch.append(threading.Thread(target=rig.sessions.set_auto, args=(id, True)))
            switch[0].start()
            time.sleep(0.2)
        tell(sid, event)

    rig.sessions._tell = slow_tell
    _delete(rig, id, []).join(10)
    switch[0].join(5)
    kinds = [type(event) for _id, event in rig.events if isinstance(event, (ApprovalAsk, Answered))]
    assert kinds == [ApprovalAsk, Answered]


def test_an_interrupt_does_not_end_the_turn_that_began_meanwhile(window, monkeypatch):
    """The turn ends by itself just as it is stopped for a message, whose own turn begins."""
    rig = window["make"]()
    id = rig.sessions.open("fake", "folder", False)
    running = rig.sessions.get(id)
    wait_for(lambda: running.session is not None)
    ended = []
    monkeypatch.setattr(running.session, "interrupt", lambda *turn: ended.append(turn))
    resolve = rig.sessions._resolve_approvals

    def another_begins(*given):
        running.session._turns += 1
        resolve(*given)

    monkeypatch.setattr(rig.sessions, "_resolve_approvals", another_begins)
    running.busy = running.hurried = True
    before = running.session._turns
    rig.sessions._interrupt(running, running.turn)
    assert ended == [(before,)]
    running.busy = running.hurried = False
