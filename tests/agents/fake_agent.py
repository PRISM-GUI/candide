"""An ACP agent for tests: speaks ACP over stdio with the SDK's agent side.

Environment: FAKE_NO_HTTP=1 advertises no HTTP MCP support, FAKE_FAIL_INIT=1 fails
initialize with "please log in". `new_session` records the MCP servers and system
prompt. Each prompt streams "echo: <text>", "mcp: <url or none>" and
"system: <system prompt or none>"; a prompt containing "edit" emits an edit tool
call with a diff of a.txt and asks permission, reporting the chosen option; a
prompt containing "die" exits the process."""

import asyncio
import os
import sys

import acp
from acp import run_agent
from acp.exceptions import RequestError
from acp.schema import (
    AgentCapabilities,
    AgentMessageChunk,
    AllowedOutcome,
    FileEditToolCallContent,
    InitializeResponse,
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
        if os.environ.get("FAKE_FAIL_INIT") == "1":
            raise RequestError(-32000, "please log in")
        no_http = os.environ.get("FAKE_NO_HTTP") == "1"
        return InitializeResponse(
            protocol_version=acp.PROTOCOL_VERSION,
            agent_capabilities=AgentCapabilities(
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
        return NewSessionResponse(session_id="fake")

    async def prompt(self, session_id, prompt, **kwargs):
        text = _prompt_text(prompt)
        if "die" in text:
            os._exit(1)
        await self._chunk(session_id, f"echo: {text}\n")
        await self._chunk(session_id, f"mcp: {self._mcp_url()}\n")
        await self._chunk(session_id, f"system: {_system_prompt_text(self.system_prompt)}\n")
        if "edit" in text:
            await self._edit_turn(session_id)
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

    async def _edit_turn(self, session_id):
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
        response = await self.conn.request_permission(
            session_id=session_id,
            tool_call=ToolCallUpdate(
                tool_call_id="call-1", title="Edit a.txt", kind="edit"
            ),
            options=[
                PermissionOption(option_id="allow", name="Allow once", kind="allow_once"),
                PermissionOption(option_id="reject", name="Reject once", kind="reject_once"),
            ],
        )
        outcome = response.outcome
        chosen = outcome.option_id if isinstance(outcome, AllowedOutcome) else "cancelled"
        await self._chunk(session_id, f"chose: {chosen}\n")


if __name__ == "__main__":
    asyncio.run(run_agent(FakeAgent()))
