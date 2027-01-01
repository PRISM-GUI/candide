import asyncio
import base64
import threading
import time

import httpx2
import pytest
from fake_requests import Web
from mcp import Client, ClientSession
from mcp.client.streamable_http import streamable_http_client

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Fact, Facts
from candide.core.languages import Languages
from candide.core.location import Location, Position, Range
from candide.core.panels import Panels
from candide.core.picture import Picture
from candide.core.workspace import Workspace
from candide.mcp_server import start_mcp, stop_mcp
from candide.plugins import http_requests

pytestmark = pytest.mark.timeout(30)


def _core(root):
    workspace = Workspace(root)
    languages = Languages.load_builtin()
    documents = Documents(languages, workspace)
    facts = Facts(":memory:")
    facts.replace(
        "test",
        "a.py",
        [
            Fact(
                "diagnostic",
                Location("a.py", Range(Position(0, 0), Position(0, 1))),
                "test",
                1,
            )
        ],
    )
    return Core(
        workspace,
        documents,
        CodeModel(documents),
        facts,
        Panels(),
        Commands(),
        languages,
    )


@pytest.fixture
def server(tmp_path):
    core = _core(tmp_path)

    def add(a: int, b: int = 1) -> int:
        return a + b

    called = []

    def delete(path: str) -> None:
        called.append(path)

    core.commands.command("demo.add")(add)
    core.commands.command("demo.delete", mutating=True)(delete)
    url, token = start_mcp(core)
    yield core, url, token, called
    stop_mcp(url)
    core.facts.close()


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


def test_tools_list_the_commands(server):
    core, url, token, _ = server

    async def tools():
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx2.AsyncClient(headers=headers) as http:
            async with streamable_http_client(url, http_client=http) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return (await session.list_tools()).tools

    listed = {tool.name: tool for tool in asyncio.run(tools())}
    assert "demo.add" in listed
    assert "facts.query" in listed
    schema = listed["demo.add"].input_schema
    assert schema["properties"]["a"]["type"] == "integer"
    assert schema["required"] == ["a"]


def _names(tools):
    return {tool.name for tool in tools}


def test_an_agent_is_told_that_the_tools_changed_and_uses_the_new_ones(server):
    """A build system that comes while the agent works: no new session."""
    core, url, token, _ = server

    async def run():
        told = asyncio.Queue()

        async def heard(message):
            if type(getattr(message, "root", message)).__name__ == "ToolListChangedNotification":
                told.put_nowait(message)

        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with streamable_http_client(url, http_client=http) as (read, write):
                async with ClientSession(read, write, message_handler=heard) as session:
                    started = await session.initialize()
                    assert started.capabilities.tools.list_changed
                    assert "demo.later" not in _names((await session.list_tools()).tools)
                    await asyncio.sleep(0.5)  # the client opens its stream after its first answer

                    with core.commands.gathered() as names:
                        core.commands.command("demo.later")(lambda: "here")
                        core.commands.command("demo.later_too")(lambda: "here")
                    await asyncio.wait_for(told.get(), 10)
                    assert {"demo.later", "demo.later_too"} <= _names((await session.list_tools()).tools)
                    assert _text(await session.call_tool("demo.later", {})) == "here"

                    core.commands.remove(names)
                    await asyncio.wait_for(told.get(), 10)
                    assert "demo.later" not in _names((await session.list_tools()).tools)
                    return told.qsize()

    assert asyncio.run(run()) == 0  # once for both


def test_a_client_of_the_newer_protocol_hears_it_too(server):
    core, url, token, _ = server

    async def run():
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
            async with Client(streamable_http_client(url, http_client=http)) as client:
                async with client.listen(tools_list_changed=True) as events:
                    core.commands.command("demo.later")(lambda: "here")
                    async for event in events:
                        return type(event).__name__, _names((await client.list_tools()).tools)

    kind, names = asyncio.run(asyncio.wait_for(run(), 20))
    assert kind == "ToolsListChanged" and "demo.later" in names


def test_the_agent_is_told_why_a_command_was_refused(server):
    core, url, token, _ = server

    def refuse(kind: str) -> str:
        raise {"value": ValueError, "runtime": RuntimeError, "rights": PermissionError}[kind](f"no project is called {kind}")

    core.commands.command("demo.refuse")(refuse)
    url, token = start_mcp(core)
    try:
        for kind in ("value", "runtime", "rights"):
            assert f"no project is called {kind}" in _text(_call(url, token, "demo.refuse", {"kind": kind}))
    finally:
        stop_mcp(url)


def test_a_command_asks_for_some_arguments_only(server):
    core, *_ = server
    asked = []
    core.commands.command("demo.give", asks=lambda arguments: arguments["to"] == "auto")(lambda to: f"given to {to}")
    url, token = start_mcp(core, approve=lambda info, arguments: asked.append(arguments) or False)
    try:
        assert "given to me" in _text(_call(url, token, "demo.give", {"to": "me"})) and asked == []
        assert "refused" in _text(_call(url, token, "demo.give", {"to": "auto"})) and asked == [{"to": "auto"}]
    finally:
        stop_mcp(url)


def test_a_request_without_a_token_is_refused(server):
    _, url, _, _ = server

    response = httpx2.get(url)

    assert response.status_code == 401


def test_a_request_with_a_wrong_token_is_refused(server):
    _, url, _, _ = server

    response = httpx2.get(url, headers={"Authorization": "Bearer wrong"})

    assert response.status_code == 401


def test_a_read_only_tool_runs(server):
    _, url, token, _ = server

    result = _call(url, token, "demo.add", {"a": 2})
    assert not result.is_error
    assert _text(result) == "3"


def test_a_mutating_tool_is_refused(server):
    _, url, token, called = server

    result = _call(url, token, "demo.delete", {"path": "a.py"})
    assert _text(result) == "refused: needs the user's approval"
    assert called == []


def test_mutating_command_runs_when_approved(tmp_path):
    core = _core(tmp_path)
    called = []

    def delete(path: str) -> None:
        called.append(path)

    core.commands.command("demo.delete", mutating=True)(delete)
    seen = []

    def approve(info, arguments):
        seen.append((info.name, arguments))
        return True

    url, token = start_mcp(core, approve=approve)
    try:
        result = _call(url, token, "demo.delete", {"path": "a.py"})
        assert not result.is_error
        assert called == ["a.py"]
        assert seen == [("demo.delete", {"path": "a.py"})]
    finally:
        stop_mcp(url)
        core.facts.close()


def test_an_approved_web_request_is_sent_only_as_the_user_read_it(tmp_path):
    changes = []

    def approve(info, arguments):
        assert info.shown(arguments)["sends"] == f"GET {web.url}/missions"
        for change in changes:
            change()
        return True

    with Web() as web:
        (tmp_path / "api.http").write_text(f"GET {web.url}/missions\n")
        core = _core(tmp_path)
        http_requests.activate(core)
        url, token = start_mcp(core, approve=approve, caller=1)
        try:
            asked = {"path": "api.http", "line": 1}
            assert _text(_call(url, token, "http.send", asked)).startswith("200 OK")
            changes.append(lambda: (tmp_path / "api.http").write_text(f"GET {web.url}/echo\n"))
            refused = _call(url, token, "http.send", asked)
            assert refused.is_error and "ask again" in _text(refused)
            assert len(web.asked) == 1
        finally:
            stop_mcp(url)
            core.facts.close()


def test_mutating_command_refused_when_denied(tmp_path):
    core = _core(tmp_path)
    called = []

    def delete(path: str) -> None:
        called.append(path)

    core.commands.command("demo.delete", mutating=True)(delete)
    url, token = start_mcp(core, approve=lambda info, arguments: False)
    try:
        result = _call(url, token, "demo.delete", {"path": "a.py"})
        assert _text(result) == "refused by the user"
        assert called == []
    finally:
        stop_mcp(url)
        core.facts.close()


def test_mutating_still_refused_without_approve(server):
    _, url, token, called = server

    result = _call(url, token, "demo.delete", {"path": "a.py"})
    assert _text(result) == "refused: needs the user's approval"
    assert called == []


def test_a_waiting_approval_does_not_block_other_calls(tmp_path):
    core = _core(tmp_path)
    release = threading.Event()
    asked = threading.Event()
    called = []
    core.commands.command("demo.add")(lambda a: a + 1)
    core.commands.command("demo.delete", mutating=True)(
        lambda path: called.append(path)
    )

    def approve(info, arguments):
        asked.set()
        return release.wait(10)

    url, token = start_mcp(core, approve=approve)
    results = []

    def ask():
        results.append(_call(url, token, "demo.delete", {"path": "a.py"}))

    worker = threading.Thread(target=ask)
    worker.start()
    try:
        assert asked.wait(5)
        assert _text(_call(url, token, "demo.add", {"a": 1})) == "2"
    finally:
        release.set()
        worker.join(10)
        stop_mcp(url)
        core.facts.close()
    assert not results[0].is_error
    assert called == ["a.py"]


def test_facts_query_refuses_writes_over_mcp(server):
    _, url, token, _ = server

    refused = _call(url, token, "facts.query", {"sql": "DROP TABLE facts"})
    assert refused.is_error

    counted = _call(
        url, token, "facts.query", {"sql": "select count(*) as n from facts"}
    )
    assert not counted.is_error
    assert '"n":1' in _text(counted).replace(" ", "")


def test_the_graph_commands_are_tools_and_answer(tmp_path):
    from candide.core.code_model import Call, HierarchyItem, Symbol
    from candide.core.location import Location, Position, Range
    from candide.plugins.symbol_graph import SymbolGraphPlugin

    (tmp_path / "a.py").write_text("def f():\n    pass\n")

    class Provider:
        def wait_ready(self, timeout):
            return True

        def definition_async(self, loc):
            return _done([loc])

        def document_symbols_async(self, path):
            at = Location("a.py", Range(Position(0, 4), Position(0, 5)))
            return _done([Symbol("f", "function", at)])

        def incoming_calls_async(self, loc):
            item = HierarchyItem("g", "function", loc)
            return _done([Call(item, ())])

    core = _core(tmp_path)
    core.code_model.add_provider("python", Provider())
    SymbolGraphPlugin(core, None)
    url, token = start_mcp(core)
    try:

        async def listing():
            headers = {"Authorization": f"Bearer {token}"}
            async with httpx2.AsyncClient(headers=headers) as http:
                async with streamable_http_client(url, http_client=http) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        return {t.name for t in (await session.list_tools()).tools}

        assert "graph.callers" in asyncio.run(listing())
        result = _call(url, token, "graph.callers", {"path": "a.py", "line": 0, "character": 4})
        assert not result.is_error
        assert '"status": "ok"' in _text(result).replace('":"', '": "')
    finally:
        stop_mcp(url)
        core.facts.close()


def _done(value):
    import concurrent.futures

    future = concurrent.futures.Future()
    future.set_result(value)
    return future


def test_a_slow_command_does_not_block_another_call(tmp_path):
    core = _core(tmp_path)
    release = threading.Event()
    core.commands.command("demo.slow")(lambda: release.wait(10) and "slow")
    core.commands.command("demo.add")(lambda a: a + 1)
    url, token = start_mcp(core)
    try:
        slow = threading.Thread(target=_call, args=(url, token, "demo.slow", {}))
        slow.start()
        assert _text(_call(url, token, "demo.add", {"a": 1})) == "2"
    finally:
        release.set()
        slow.join()
        stop_mcp(url)
        core.facts.close()


def test_a_picture_reaches_the_agent_as_an_image(server):
    core, _url, _token, _ = server
    core.commands.command("demo.picture")(lambda: Picture(b"\x89PNG bytes"))
    url, token = start_mcp(core)
    try:
        (image,) = _call(url, token, "demo.picture", {}).content
        assert image.type == "image"
        assert base64.b64decode(image.data) == b"\x89PNG bytes"
        assert "image/png" in image.model_dump(by_alias=True).values()
    finally:
        stop_mcp(url)


def test_what_a_command_says_of_an_argument_is_in_the_tools_schema():
    from typing import Annotated

    import pydantic
    from mcp.server.mcpserver import MCPServer

    from candide.mcp_server import _tool

    commands = Commands()

    @commands.command("agents.go")
    def go(where: Annotated[str, pydantic.Field(description="project, leader or a ref")] = "project") -> str:
        return where

    (info,) = commands.list()
    server = MCPServer("test")
    server.add_tool(_tool(None, info, None, None), name=info.name, description=info.doc, structured_output=False)
    (tool,) = asyncio.run(server.list_tools())
    assert tool.input_schema["properties"]["where"] == {"default": "project", "description": "project, leader or a ref", "type": "string"}


def test_a_long_call_says_where_its_time_went_and_what_else_there_is_to_tell(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.call_times._WORTH_SAYING", 0.2)
    core = _core(tmp_path)
    core.commands.command("demo.pair", mutating=True)(lambda: (True, "done"))
    core.commands.command("demo.quick")(lambda: "quick")
    told = []

    def approve(_info, _arguments):
        time.sleep(0.3)
        return True

    url, token = start_mcp(core, approve=approve, told=lambda *about: told.append(about) or ("a word" if about[0] == "demo.pair" else ""))
    try:
        *answer, times, more = [block.text for block in _call(url, token, "demo.pair", {}).content]
        assert answer == ["true", "done"] and "waiting for the user" in times and more == "a word"
        assert told == [("demo.pair", {}, (True, "done"))]
        assert [block.text for block in _call(url, token, "demo.quick", {}).content] == ["quick"]
    finally:
        stop_mcp(url)
