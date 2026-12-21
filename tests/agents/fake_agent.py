"""An ACP agent for tests: speaks ACP over stdio with the SDK's agent side.

Environment: FAKE_NO_HTTP=1 advertises no HTTP MCP support, FAKE_FAIL_INIT=1 fails
initialize with "please log in", FAKE_NO_LOAD=1 advertises no session/load. `new_session` records the MCP servers and system
prompt. Each prompt streams "echo: <text>", "mcp: <url or none>" and
"system: <system prompt or none>"; a prompt containing "edit" emits an edit tool
call with a diff of a.txt and asks permission, reporting the chosen option; a
prompt containing "die" exits the process."""

import asyncio
import os
import sys
import time

if os.environ.get("FAKE_IGNORE_EOF") == "1":
    import threading

    threading.Thread(target=time.sleep, args=(60,)).start()

import acp
from acp import run_agent
from acp.exceptions import RequestError
from acp.schema import (
    AgentCapabilities,
    AgentMessageChunk,
    AllowedOutcome,
    FileEditToolCallContent,
    InitializeResponse,
    LoadSessionResponse,
    McpCapabilities,
    NewSessionResponse,
    PermissionOption,
    PromptResponse,
    RequestPermissionResponse,
    SessionCapabilities,
    SessionSystemPromptCapabilities,
    TextContentBlock,
    ToolCallStart,
    ToolCallUpdate,
    UserMessageChunk,
)


def _text_of(content):
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return content.get("text", "")
    return getattr(content, "text", "") or ""


def _system_prompt_text(system_prompt):
    if system_prompt is None:
        return "none"
    if isinstance(system_prompt, dict):
        content = system_prompt.get("content", [])
    else:
        content = getattr(system_prompt, "content", [])
    text = "".join(_text_of(item) for item in content or [])
    return text or "none"


def _prompt_text(prompt):
    return "\n".join(
        text for block in prompt if (text := _text_of(block))
    )


class FakeAgent:
    def __init__(self):
        self.conn = None
        self.mcp_servers = []
        self.system_prompt = None

    def on_connect(self, conn):
        self.conn = conn

    async def initialize(
        self, protocol_version, client_capabilities=None, client_info=None, **kwargs
    ):
        if os.environ.get("FAKE_SLOW_INIT"):
            await asyncio.sleep(float(os.environ["FAKE_SLOW_INIT"]))
        if os.environ.get("FAKE_FAIL_INIT") == "1":
            sys.stderr.write("please log in\n")
            sys.stderr.flush()
            raise RequestError(-32000, "please log in")
        no_http = os.environ.get("FAKE_NO_HTTP") == "1"
        return InitializeResponse(
            protocol_version=acp.PROTOCOL_VERSION,
            agent_capabilities=AgentCapabilities(
                load_session=os.environ.get("FAKE_NO_LOAD") != "1",
                mcp_capabilities=McpCapabilities(http=not no_http),
                session_capabilities=SessionCapabilities(
                    system_prompt=SessionSystemPromptCapabilities()
                ),
            ),
        )

    async def new_session(
        self,
        cwd,
        additional_directories=None,
        mcp_servers=None,
        system_prompt=None,
        config_options=None,
        **kwargs,
    ):
        self.mcp_servers = list(mcp_servers or [])
        self.system_prompt = system_prompt
        return NewSessionResponse(session_id=f"fake-{os.getpid()}")

    async def load_session(self, cwd, session_id, mcp_servers=None, system_prompt=None, **kwargs):
        if session_id == "lost":
            raise RequestError(-32002, "no such conversation")
        await self.new_session(cwd, mcp_servers=mcp_servers, system_prompt=system_prompt)
        for update in (
            UserMessageChunk(content=TextContentBlock(text="PREAMBLE\n\nThe user's first message:\nfirst question")),
            AgentMessageChunk(content=TextContentBlock(text="first answer")),
        ):
            await self.conn.session_update(session_id=session_id, update=update)
        return LoadSessionResponse()

    async def prompt(self, session_id, prompt, **kwargs):
        text = _prompt_text(prompt)
        keyword = text.splitlines()[-1] if text else ""
        if "die" in keyword:
            os._exit(1)
        if "unicode" in keyword:
            data = ("é" * 5000 + "\n").encode("utf-8")
            sys.stderr.buffer.write(data[:1])
            sys.stderr.buffer.flush()
            time.sleep(0.02)
            sys.stderr.buffer.write(data[1:])
            sys.stderr.buffer.flush()
            os._exit(1)
        if "warn" in keyword:
            sys.stderr.write("agent warning\n")
            sys.stderr.flush()
        if "noisy" in keyword:
            sys.stderr.write("x" * (4 * 1024 * 1024) + "\n")
            sys.stderr.flush()
        if "fail" in keyword:
            raise RequestError(-32000, "prompt failed")
        await self._chunk(session_id, f"echo: {text}\n")
        await self._chunk(session_id, f"mcp: {self._mcp_url()}\n")
        await self._chunk(session_id, f"system: {_system_prompt_text(self.system_prompt)}\n")
        if keyword.startswith("read "):
            await self._read_turn(session_id, keyword)
        if "edit" in keyword:
            await self._edit_turn(session_id, "no-allow" in keyword)
        return PromptResponse(stop_reason="end_turn")

    async def cancel(self, session_id, **kwargs):
        return None

    def _mcp_url(self):
        if not self.mcp_servers:
            return "none"
        first = self.mcp_servers[0]
        if isinstance(first, dict):
            return first.get("url") or "none"
        return getattr(first, "url", None) or "none"

    async def _chunk(self, session_id, text):
        await self.conn.session_update(
            session_id=session_id,
            update=AgentMessageChunk(content=TextContentBlock(text=text)),
        )

    async def _read_turn(self, session_id, text):
        parts = text.split()
        path = parts[1]
        line = limit = None
        if len(parts) >= 5 and parts[2] == "lines":
            line = int(parts[3])
            limit = int(parts[4])
        try:
            response = await self.conn.read_text_file(
                session_id=session_id, path=path, line=line, limit=limit
            )
            await self._chunk(session_id, f"read ok: {response.content}")
        except acp.RequestError as error:
            await self._chunk(session_id, f"read error: {error}")

    async def _edit_turn(self, session_id, no_allow=False):
        await self.conn.session_update(
            session_id=session_id,
            update=ToolCallStart(
                tool_call_id="call-1",
                title="Edit a.txt",
                kind="edit",
                status="pending",
                content=[
                    FileEditToolCallContent(
                        path="a.txt", old_text="x", new_text="y"
                    )
                ],
            ),
        )
        options = [
            PermissionOption(option_id="allow", name="Allow once", kind="allow_once"),
            PermissionOption(option_id="reject", name="Reject once", kind="reject_once"),
        ]
        if no_allow:
            options = [
                PermissionOption(option_id="reject", name="Reject once", kind="reject_once")
            ]
        response = await self.conn.request_permission(
            session_id=session_id,
            tool_call=ToolCallUpdate(
                tool_call_id="call-1", title="Edit a.txt", kind="edit"
            ),
            options=options,
        )
        outcome = response.outcome
        chosen = outcome.option_id if isinstance(outcome, AllowedOutcome) else "cancelled"
        await self._chunk(session_id, f"chose: {chosen}\n")


if __name__ == "__main__":
    asyncio.run(run_agent(FakeAgent()))
