import pathlib
import sys
import time

import pytest

from candide.agents.events import (
    Diff,
    MessageChunk,
    Notice,
    PermissionAsk,
    SessionEnded,
    ToolCall,
    TurnEnded,
)
from candide.agents.session import AgentSession
from candide.core.agents import AgentSpec

pytestmark = pytest.mark.timeout(30)

FAKE_AGENT = pathlib.Path(__file__).with_name("fake_agent.py")


def wait_for(condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timed out")


class Rig:
    def __init__(self, root, *, system_prompt=False, auto=False, mcp=None, preamble=""):
        self.root = root
        self.events = []
        spec = AgentSpec(
            name="claude" if system_prompt else "opencode",
            title="Claude Code" if system_prompt else "opencode",
            command=(sys.executable, str(FAKE_AGENT)),
            system_prompt=system_prompt,
        )
        self.session = AgentSession(
            spec,
            root,
            self.events.append,
            auto=auto,
            mcp=mcp,
            preamble=preamble,
        )

    def text(self):
        return "".join(event.text for event in self.events if isinstance(event, MessageChunk))

    def wait_for(self, kind, count=1, seconds=10.0):
        def found():
            matches = [event for event in self.events if isinstance(event, kind)]
            return matches[count - 1] if len(matches) >= count else None

        wait_for(lambda: found() is not None, seconds)
        return found()


@pytest.fixture
def make_rig(tmp_path):
    made = []

    def make(**kwargs):
        rig = Rig(tmp_path, **kwargs)
        made.append(rig)
        rig.session.start()
        return rig

    yield make
    for rig in made:
        rig.session.stop()


@pytest.fixture
def rig(make_rig):
    return make_rig()


@pytest.fixture
def rig_auto(make_rig):
    return make_rig(auto=True)


@pytest.fixture
def rig_with_mcp(make_rig):
    return make_rig(
        system_prompt=True,
        preamble="PREAMBLE",
        mcp=("http://127.0.0.1:1234", "secret-token"),
    )


def test_prompt_streams_the_reply_and_ends_the_turn(rig):
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "echo: hello" in rig.text()


def test_mcp_and_preamble_reach_the_agent(rig_with_mcp):
    rig_with_mcp.session.prompt("hello")
    rig_with_mcp.wait_for(TurnEnded)
    text = rig_with_mcp.text()
    assert "mcp: http://127.0.0.1:" in text and "system: PREAMBLE" in text


def test_preamble_goes_in_the_first_prompt_without_system_prompt(make_rig):
    rig = make_rig(preamble="PREAMBLE")
    rig.session.prompt("hello")
    rig.wait_for(TurnEnded)
    assert "PREAMBLE" in rig.text() and "hello" in rig.text()
    rig.session.prompt("again")
    rig.wait_for(TurnEnded, count=2)
    assert rig.text().count("PREAMBLE") == 1


def test_no_http_mcp_gives_a_notice(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_NO_HTTP", "1")
    rig = make_rig(mcp=("http://127.0.0.1:1234", "secret-token"))
    notice = rig.wait_for(Notice)
    assert "no HTTP MCP" in notice.text


def test_permission_waits_for_the_answer(rig):
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    rig.session.answer(ask.id, "reject")
    rig.wait_for(TurnEnded)
    assert "chose: reject" in rig.text()


def test_auto_answers_allow_once_and_still_reports(rig_auto):
    rig_auto.session.prompt("edit")
    ask = rig_auto.wait_for(PermissionAsk)
    assert ask.auto is True
    assert ("allow", "Allow once", "allow_once") in ask.options
    rig_auto.wait_for(TurnEnded)
    assert "chose: allow" in rig_auto.text()


def test_tool_call_carries_its_diff(rig):
    rig.session.prompt("edit")
    call = rig.wait_for(ToolCall)
    assert call.kind == "edit" and call.diffs == (Diff("a.txt", "x", "y"),)


def test_agent_exit_mid_turn_ends_the_session(rig):
    rig.session.prompt("die")
    ended = rig.wait_for(SessionEnded)
    assert ended.message
    rig.session.answer(1, None)


def test_agent_error_on_initialize_shows_its_message(make_rig, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL_INIT", "1")
    rig = make_rig()
    ended = rig.wait_for(SessionEnded)
    assert "please log in" in ended.message


def test_stop_denies_a_pending_ask_and_ends_the_process(rig):
    rig.session.prompt("edit")
    ask = rig.wait_for(PermissionAsk)
    assert not ask.auto
    rig.session.stop()
    rig.session.stop()
    ended = rig.wait_for(SessionEnded)
    assert ended.message
    rig.session.answer(ask.id, None)
