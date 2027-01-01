"""The tools of one MCP server: the project's commands, as they come and go. Each client is told once that the list changed, so an agent
needs no new session."""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Callable

from mcp.server.lowlevel import NotificationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged

from candide.core.commands import CommandInfo, Commands

_LOGGER = logging.getLogger(__name__)
_SETTLE_SECONDS = 0.2  # a plugin registers its commands one by one


class Tools:
    """Changed on the server's loop only, which lists them too."""

    def __init__(self, commands: Commands, made: Callable[[CommandInfo], Callable]):
        self._commands, self._made = commands, made
        self._sessions: list = []  # of the clients that began with `initialize`: the newer ones listen to `_bus`
        self._bus = InMemorySubscriptionBus()
        self.server = MCPServer("candide", subscriptions=self._bus, middleware=[self._noted])
        _says_that_its_tools_change(self.server)
        self._there: dict[str, CommandInfo] = {}
        self._update()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._later: asyncio.TimerHandle | None = None
        self._telling: asyncio.Task | None = None
        self._unobserve: Callable[[], None] = lambda: None

    def follow(self) -> None:
        """On the server's loop."""
        self._loop = asyncio.get_running_loop()
        self._unobserve = self._commands.observe(self._changed)
        self._look_soon()  # at what came before

    def stop(self) -> None:
        self._unobserve()

    def _changed(self) -> None:
        """Any thread."""
        try:
            self._loop.call_soon_threadsafe(self._look_soon)
        except RuntimeError:  # the loop has ended
            self._unobserve()

    def _look_soon(self) -> None:
        if self._later is None:
            self._later = self._loop.call_later(_SETTLE_SECONDS, self._look)

    def _look(self) -> None:
        self._later = None
        if self._update():
            self._telling = self._loop.create_task(self._tell())

    def _update(self) -> bool:
        """Whether a client would see another list."""
        before, self._there = self._there, {info.name: info for info in self._commands.list()}
        for name, info in before.items():
            if self._there.get(name) is not info:
                self.server.remove_tool(name)
        for name, info in self._there.items():
            if before.get(name) is not info:
                self.server.add_tool(self._made(info), name=name, description=info.doc, structured_output=False)
        return {name: (info.doc, info.schema) for name, info in before.items()} != {name: (info.doc, info.schema) for name, info in self._there.items()}

    async def _tell(self) -> None:
        await self._bus.publish(ToolsListChanged())
        for session in list(self._sessions):
            try:
                await session.send_tool_list_changed()
            except Exception:
                _LOGGER.warning("an agent was not told of the new tools", exc_info=True)
                self._sessions.remove(session)  # it is gone, or began anew

    async def _noted(self, ctx, call_next):
        if ctx.method == "initialize":
            self._sessions.append(ctx.session)
        return await call_next(ctx)


def _says_that_its_tools_change(server: MCPServer) -> None:
    """A client that is not told so as it begins may not listen. MCPServer has no argument for it."""
    inner = server._lowlevel_server
    inner.create_initialization_options = functools.partial(inner.create_initialization_options, NotificationOptions(tools_changed=True))
