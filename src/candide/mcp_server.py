from __future__ import annotations

import asyncio
import inspect
import secrets
import threading
import time
from collections.abc import Callable
from typing import Annotated, Any

import pydantic

import uvicorn
from mcp.server.mcpserver import Image
from mcp.server.mcpserver.exceptions import ToolError
from starlette.responses import Response

from candide.core.commands import CALLER, CommandInfo
from candide.core.core import Core
from candide.core.picture import Picture
from candide.mcp_tools import Tools

_TYPES = {
    "integer": int,
    "number": float,
    "string": str,
    "boolean": bool,
    "array": list,
    "object": dict,
}

_RUNNING: dict[str, tuple[uvicorn.Server, threading.Thread, Tools]] = {}


def start_mcp(
    core: Core,
    port: int = 0,
    approve: Callable[[CommandInfo, dict], bool | str] | None = None,
    caller: int | None = None,
) -> tuple[str, str]:
    tools = Tools(core.commands, lambda info: _tool(core, info, approve, caller))
    token = secrets.token_urlsafe(32)
    app = _BearerAuth(tools.server.streamable_http_app(host="127.0.0.1"), token)
    running = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=lambda: asyncio.run(_serve(running, tools)), name="candide-mcp", daemon=True)
    thread.start()
    _wait_until_started(running, thread)
    address = running.servers[0].sockets[0].getsockname()
    url = f"http://127.0.0.1:{address[1]}/mcp"
    _RUNNING[url] = (running, thread, tools)
    return url, token


async def _serve(running: uvicorn.Server, tools: Tools) -> None:
    tools.follow()
    await running.serve()


class _BearerAuth:
    def __init__(self, app, token: str):
        self._app = app
        self._expected = f"Bearer {token}"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            supplied = headers.get(b"authorization", b"").decode("latin-1")
            if not secrets.compare_digest(supplied, self._expected):
                response = Response(
                    "unauthorized",
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self._app(scope, receive, send)


def stop_mcp(url: str) -> None:
    running, thread, tools = _RUNNING.pop(url)
    tools.stop()
    running.should_exit = True
    thread.join(10)


def _wait_until_started(server: uvicorn.Server, thread: threading.Thread) -> None:
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("the MCP server did not start")
        time.sleep(0.01)


def _tool(core: Core, info: CommandInfo, approve, caller: int | None):
    def call(**arguments: Any):
        before = CALLER.set(caller)  # also while it is asked: who asks may tell whether the user is asked
        try:
            if info.needs_approval(arguments):
                if approve is None:
                    return "refused: needs the user's approval"
                verdict = approve(info, arguments)
                if isinstance(verdict, str):
                    return f"refused: {verdict}"
                if not verdict:
                    return "refused by the user"
            if info.name not in core.commands:
                raise ToolError(f"{info.name} is gone: the project's files changed, and it has no use for it any more")
            answer = core.commands.run(info.name, **arguments)
        except (PermissionError, ValueError, RuntimeError) as error:  # else the agent is not told why
            raise ToolError(str(error)) from error
        finally:
            CALLER.reset(before)
        return Image(data=answer.png, format="png") if isinstance(answer, Picture) else answer

    call.__signature__ = _signature(info.schema)
    return call


def _described(annotation, description: str):
    """What a command says of an argument goes in the tool's schema, for the agent."""
    return Annotated[annotation, pydantic.Field(description=description)] if description else annotation


def _signature(schema: dict) -> inspect.Signature:
    required = set(schema.get("required", ()))
    parameters = [
        inspect.Parameter(
            name,
            inspect.Parameter.KEYWORD_ONLY,
            annotation=_described(_TYPES.get(field.get("type"), Any), field.get("description", "")),
            default=inspect.Parameter.empty
            if name in required
            else field.get("default"),
        )
        for name, field in schema.get("properties", {}).items()
    ]
    return inspect.Signature(parameters)
