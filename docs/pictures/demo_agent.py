"""The agent of the manual's pictures: a small program that speaks as Claude Code or opencode do, and knows one task. No model is behind
it. What it says it did, it does: it edits the file, runs the tests and tells what they said."""

import asyncio
import pathlib
import re
import subprocess

import acp
from acp import schema

FILE = "rainfall/seasons.py"
WRONG, RIGHT = "NAMES[(reading.day.month - 1) // 3]", "NAMES[reading.day.month % 12 // 3]"
STEPS = ("Find where the season is worked out", "Correct it", "Run the tests")


class DemoAgent:
    def on_connect(self, conn):
        self.conn = conn

    async def initialize(self, protocol_version, client_capabilities=None, client_info=None, **_):
        session = schema.SessionCapabilities(system_prompt=schema.SessionSystemPromptCapabilities())
        able = schema.AgentCapabilities(mcp_capabilities=schema.McpCapabilities(http=True), session_capabilities=session)
        return schema.InitializeResponse(protocol_version=acp.PROTOCOL_VERSION, agent_capabilities=able)

    async def new_session(self, cwd, **_):
        self.root = pathlib.Path(cwd)
        return schema.NewSessionResponse(session_id="demo")

    async def cancel(self, session_id, **_):
        return None

    async def prompt(self, session_id, prompt, **_):
        await self._plan(0)
        await self._say("I look for the function that names the season of a day.\n\n")
        text = (self.root / FILE).read_text()
        await self._tool("read", f"Read {FILE}", "read")
        await asyncio.sleep(1.5)
        await self._plan(1)
        await self._say("It counts the months from January, so December falls with October and November. Winter has to start in December.\n\n")
        new = text.replace(WRONG, RIGHT)
        if await self._may("edit", f"Edit {FILE}", schema.FileEditToolCallContent(path=FILE, old_text=text, new_text=new)):
            (self.root / FILE).write_text(new)
        await asyncio.sleep(1.5)
        await self._plan(2)
        said = await self._tests()
        await self._plan(3)
        await self._say(f"December is in winter now, and nothing else changed. The tests: {said}.\n")
        return schema.PromptResponse(stop_reason="end_turn")

    async def _tests(self) -> str:
        python = next(folder / ".venv/bin/python" for folder in (self.root, *self.root.parents, *self.root.parent.glob("*")) if (folder / ".venv").is_dir())
        command = "python -m pytest -q"
        await self._tool("tests", command, "execute", status="in_progress")
        ran = await asyncio.to_thread(subprocess.run, [python, *command.split()[1:]], cwd=self.root, capture_output=True, text=True)
        output = ran.stdout.strip()
        shown = schema.ContentToolCallContent(type="content", content=schema.TextContentBlock(type="text", text=f"```\n{output}\n```"))
        await self._send(schema.ToolCallProgress(tool_call_id="tests", status="completed", content=[shown]))
        return re.search(r"\d+ (passed|failed)[^\n]*?(?= in )", output).group()

    async def _plan(self, done: int) -> None:
        states = ["completed"] * done + ["in_progress"] + ["pending"] * len(STEPS)
        entries = [schema.PlanEntry(content=step, status=state, priority="medium") for step, state in zip(STEPS, states)]
        await self._send(schema.AgentPlanUpdate(entries=entries))

    async def _say(self, text: str) -> None:
        for word in re.findall(r"\S*\s+", text):
            await self._send(schema.AgentMessageChunk(content=schema.TextContentBlock(type="text", text=word)))

    async def _tool(self, id: str, title: str, kind: str, status: str = "completed", content=None) -> None:
        raw = {"command": title} if kind == "execute" else None
        await self._send(schema.ToolCallStart(tool_call_id=id, title=title, kind=kind, status=status, content=content, raw_input=raw))

    async def _may(self, id: str, title: str, change) -> bool:
        """The user's answer."""
        await self._tool(id, title, "edit", "pending", [change])
        options = [schema.PermissionOption(option_id=kind, name=name, kind=kind) for kind, name in (("allow_once", "Allow"), ("reject_once", "Reject"))]
        answer = await self.conn.request_permission(session_id="demo", tool_call=schema.ToolCallUpdate(tool_call_id=id, title=title, kind="edit"), options=options)
        allowed = getattr(answer.outcome, "option_id", "") == "allow_once"
        await self._send(schema.ToolCallProgress(tool_call_id=id, status="completed" if allowed else "failed"))
        return allowed

    async def _send(self, update) -> None:
        await self.conn.session_update(session_id="demo", update=update)


if __name__ == "__main__":
    asyncio.run(acp.run_agent(DemoAgent()))
