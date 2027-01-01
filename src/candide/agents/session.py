from __future__ import annotations

import asyncio
import base64
import codecs
import contextlib
import logging
import os
import shlex
import subprocess
import threading
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import acp
from acp.schema import (
    AgentMessageChunk,
    AgentThoughtChunk,
    AllowedOutcome,
    ClientCapabilities,
    CurrentModeUpdate,
    ConfigOptionUpdate,
    DeniedOutcome,
    FileSystemCapabilities,
    HttpHeader,
    HttpMcpServer,
    ImageContentBlock,
    Implementation,
    PermissionOption,
    ReadTextFileResponse,
    RequestPermissionResponse,
    ResourceContentBlock,
    SystemPrompt,
    TextContentBlock,
    ToolCallProgress,
    ToolCallStart,
    ToolCallUpdate,
    UserMessageChunk,
    WriteTextFileResponse,
)

from candide import __version__
from candide.agents.events import (
    Commands,
    Diff,
    MessageChunk,
    Notice,
    Option,
    OptionsChanged,
    PermissionAsk,
    PromptImage,
    SessionEnded,
    ThoughtChunk,
    ToolCall,
    TurnEnded,
    UserMessage,
)
from candide.agents.preamble import GAINED
from candide.agents.preferences import KEPT
from candide.agents.remote import Machine
from candide.agents.updates import options_of, quota_of, status_event, with_mode
from candide.core import fpga_tools
from candide.core.agents import AgentMissing, AgentSpec, cli_environment, resolve_command
from candide.core.files import save_text
from candide.core.workspace import is_network_path

_LOGGER = logging.getLogger(__name__)


_CLOSE_WAIT_SECONDS = 2.0


def _is_windows() -> bool:
    return os.name == "nt"


def _taskkill_tree(pid: int) -> None:
    """Windows ends only the process it is asked to: the adapter's own children need /T."""
    subprocess.run(
        ["taskkill", "/T", "/F", "/PID", str(pid)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


class _UnknownNotificationNoise(logging.Filter):
    """claude-agent-acp sends notifications the SDK has no handler for (auth/status_update,
    quota/status_update); the SDK logs each "Method not found" with a traceback."""

    def filter(self, record: logging.LogRecord) -> bool:
        error = record.exc_info[1] if record.exc_info else None
        return not (isinstance(error, acp.RequestError) and error.code == -32601)


logging.getLogger("acp.connection").addFilter(_UnknownNotificationNoise())
_MAX_STDERR_LINE = 500


# Between the preamble and the first prompt, for an agent that takes no system prompt.
_PROMPT_MARK = "\n\nThe user's first message:\n"
_NEWS_MARK = "\n\nThe user's message:\n"  # the same, between what Candide has to say since and a later one
# After a message for which the agent's turn was stopped: else some answer it, and leave what they were doing.
_GO_ON = (
    "\n\n(From Candide: your turn was stopped to hand you this message at once. Unless it says otherwise, go on with what you "
    "were doing, with this in mind.)"
)


class _Client:
    def __init__(self, session: AgentSession):
        self._session = session

    async def session_update(self, session_id, update, **kwargs):
        self._session._on_update(update)

    async def request_permission(self, session_id, tool_call, options, **kwargs):
        return await self._session._permission(tool_call, options)

    async def read_text_file(self, session_id, path, line=None, limit=None, **kwargs):
        return self._session._read_text(path, line, limit)

    async def write_text_file(self, session_id, path, content, **kwargs):
        return self._session._write_text(path, content)


class AgentSession:
    """One ACP agent process and its client connection.

    Events are delivered on the session's loop thread; callers post to the UI.
    `write_file(path, text, seen)` writes a file that has unsaved edits, unless they are not in `seen`,
    what the agent last read: False then, and None for any other file, which is written on disk.
    `conversation` continues a past one, which the agent replays as events; `on_prompt` is told
    the conversation's id with each prompt sent. `projects`: folders whose programs are never run as the agent.
    `news`: what Candide has to tell the agent with the user's next message, "" for nothing.
    `machine`: another computer where the agent works, on its own files; `cwd` is then their mirror here.
    """

    def __init__(
        self,
        spec: AgentSpec,
        cwd: Path,
        on_event: Callable[[object], None],
        *,
        projects: tuple[Path, ...] = (),
        auto: bool = False,
        mcp: tuple[str, str] | None = None,
        preamble: str = "",
        bare_preamble: str = "",
        news: Callable[[], str] = lambda: "",
        read_file: Callable[[Path], str | None] = lambda p: None,
        write_file: Callable[[Path, str, str | None], bool | None] = lambda p, text, seen: None,
        conversation: str | None = None,
        on_prompt: Callable[[str, str], None] = lambda conversation, text: None,
        preferred: Mapping[str, str | bool] | None = None,
        chosen: Mapping[str, str | bool] | None = None,
        on_picked: Callable[[str, str | bool], None] = lambda category, value: None,
        is_windows: Callable[[], bool] = _is_windows,
        kill_tree: Callable[[int], None] = _taskkill_tree,
        machine: Machine | None = None,
    ):
        self._spec = spec
        self._cwd = Path(cwd)
        self._machine = machine
        self._projects = (self._cwd, *projects)
        self._on_event = on_event
        self._auto = auto
        self._mcp = mcp
        self._preamble = preamble
        self._bare_preamble = bare_preamble
        self._news = news
        self._read_file = read_file
        self._write_file = write_file
        self._seen: dict[Path, str] = {}  # each file's text when the agent last read or wrote it
        self._is_windows = is_windows
        self._kill_tree = kill_tree
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        self._ready: asyncio.Event | None = None
        self._conn = None
        self._process = None
        self._session_id: str | None = None
        self._conversation = conversation
        self._on_prompt = on_prompt
        self.takes_images: bool | None = None  # None until the agent has answered
        self._preferred = preferred or {}  # option category -> what a new conversation starts with
        self._chosen = chosen or {}  # the same, for one that is taken up too
        self._on_picked = on_picked  # (category, value) the user picked and the agent took
        self._pending: dict[int, asyncio.Future] = {}
        self._pending_allow_once: dict[int, str | None] = {}
        self._pending_info: dict[int, tuple[str, tuple[tuple[str, str, str], ...]]] = {}
        self._pending_tool: dict[int, str] = {}  # the call each permission is asked for
        self._asks = 0
        self._tool_calls: dict[str, dict[str, Any]] = {}
        self._preamble_sent = conversation is not None
        self._options: tuple[Option, ...] = ()
        self._commands: frozenset[str] = frozenset()
        self._turn_lock = threading.Lock()
        self._turn_running = False
        self._turns = 0  # given so far
        self._turn_task: asyncio.Task | None = None
        self._main_task: asyncio.Task | None = None
        self._stderr: deque[str] = deque(maxlen=20)
        self._stderr_task: asyncio.Task | None = None
        self._stopping_itself = False
        self._stopping = False
        self._ended = False

    @property
    def auto(self) -> bool:
        return self._auto

    @auto.setter
    def auto(self, value: bool) -> None:
        self._auto = value
        if not value:
            return
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._auto_answer_pending)
            except RuntimeError:
                pass

    @property
    def working(self) -> bool:
        """From a prompt until the agent's turn ends."""
        return self._turn_running

    @property
    def questions(self) -> list[str]:
        """What it asks the user now."""
        return [title for title, _options in list(self._pending_info.values())]

    def start(self) -> None:
        if self._stopping or self._thread is not None:
            return
        self._started.clear()
        self._thread = threading.Thread(
            target=self._run, name="candide-agent", daemon=True
        )
        self._thread.start()
        self._started.wait(5)
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._schedule_main)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._ready = asyncio.Event()
        self._loop = loop
        self._started.set()
        try:
            loop.run_forever()
        finally:
            loop.close()
            self._loop = None
            self._thread = None

    def _schedule_main(self) -> None:
        if self._stopping:
            self._end_session("Session stopped")
            return
        self._main_task = asyncio.get_running_loop().create_task(self._main())

    async def _main(self) -> None:
        try:
            command = self._command()
            if isinstance(command, AgentMissing):
                self._end_session(str(command))
                return
            async with acp.spawn_agent_process(
                _Client(self),
                command[0],
                *command[1:],
                env={**os.environ, **await asyncio.to_thread(self._own_environment)},
                cwd=str(self._cwd),
                transport_kwargs={"stderr": asyncio.subprocess.PIPE},  # acp 1.2 leaves it to the window's own
                observers=[self._on_message],
            ) as (conn, process):
                self._conn = conn
                self._process = process
                self._stderr_task = asyncio.create_task(self._drain_stderr(process))
                try:
                    if not await self._begin(conn):
                        return
                except Exception as error:
                    if self._machine is None:
                        raise
                    await self._connection_lost(error)
                    return
                self._set_ready()
                try:
                    await self._serve(process)
                finally:
                    await self._reap_tree(process)
        except asyncio.CancelledError:
            return
        except Exception as error:
            await self._flush_stderr()
            self._end_session(_error_message(error), stderr=True)
        finally:
            await self._flush_stderr()
            task = self._stderr_task
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
            self._stderr_task = None
            self._conn = None
            self._resolve_pending(None)
            self._set_ready()
            self._end_session("Session ended")

    def _own_environment(self) -> dict[str, str]:
        """The tools Candide keeps are found in its shell too. It asks the user's program its version: on another machine, theirs is what runs."""
        if self._machine is not None:
            return {}
        return {"PATH": fpga_tools.after(os.environ.get("PATH", "")), **cli_environment(self._spec, outside=self._projects)}

    def _command(self) -> list[str] | AgentMissing:
        if self._machine is not None:
            return self._machine.command(self._spec)
        return resolve_command(self._spec, outside=self._projects)

    async def _begin(self, conn) -> bool:
        """False when the agent cannot do what is asked: the session ended with the reason."""
        works_here = self._machine is None
        response = await conn.initialize(
            protocol_version=acp.PROTOCOL_VERSION,
            client_capabilities=ClientCapabilities(
                fs=FileSystemCapabilities(read_text_file=works_here, write_text_file=works_here),
                terminal=False,
            ),
            client_info=Implementation(name="candide", version=__version__),
        )
        self.takes_images = _can_see(response)
        mcp_servers = self._mcp_servers(response)
        if self._conversation is not None and not _can_load(response):
            self._end_session(f"{self._spec.title} cannot continue a past conversation")
            return False
        self._session_id = await self._open_conversation(
            conn,
            cwd=str(self._cwd.resolve()) if self._machine is None else self._machine.folder,
            mcp_servers=mcp_servers,
            system_prompt=self._system_prompt(),
        )
        return True

    async def _open_conversation(self, conn, **where) -> str:
        if self._conversation is None:
            opened = await conn.new_session(**where)
            id, wanted = opened.session_id, {**self._preferred, **self._chosen}
        else:
            opened = await conn.load_session(session_id=self._conversation, **where)
            id, wanted = self._conversation, self._chosen
        self._options = options_of(opened.config_options)
        for category in [category for category in KEPT if category in wanted]:
            await self._prefer(conn, id, category, wanted[category])
        self._show_options(self._options)
        return id

    async def _prefer(self, conn, session_id: str, category: str, value: str | bool) -> None:
        """Sets what the user picked last time, when the agent still offers it."""
        option = next((option for option in self._options if option.category == category), None)
        if option is None or option.value == value or value not in {each.value for each in option.values}:
            return
        try:
            answer = await conn.set_config_option(config_id=option.id, session_id=session_id, value=value)
        except Exception as error:  # the session is as good with the agent's own choice
            _LOGGER.warning("%s refused %s for its %s: %s", self._spec.name, value, category, error)
        else:
            self._options = options_of(answer.config_options)

    async def _reap_tree(self, process) -> None:
        if not self._is_windows():
            return
        with contextlib.suppress(Exception):
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), _CLOSE_WAIT_SECONDS)
        except asyncio.TimeoutError:
            await asyncio.to_thread(self._kill_tree, process.pid)

    async def _drain_stderr(self, process) -> None:
        stream = getattr(process, "stderr", None)
        if stream is None:
            return
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        pending = ""

        def feed(text: str) -> None:
            nonlocal pending
            while text:
                if "\n" in text:
                    line, text = text.split("\n", 1)
                    self._remember_stderr(pending + line)
                    pending = ""
                else:
                    if len(pending) < _MAX_STDERR_LINE:
                        pending = (pending + text)[:_MAX_STDERR_LINE]
                    text = ""

        try:
            while True:
                chunk = await stream.read(4096)
                if not chunk:
                    feed(decoder.decode(b"", final=True))
                    break
                feed(decoder.decode(chunk))
            if pending:
                self._remember_stderr(pending)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    def _remember_stderr(self, line: str) -> None:
        line = line.rstrip("\r")[:_MAX_STDERR_LINE]
        self._stderr.append(line)
        _LOGGER.debug("agent stderr: %s", line)

    async def _flush_stderr(self) -> None:
        task = self._stderr_task
        if task is None or task.done():
            return
        try:
            await asyncio.wait_for(asyncio.shield(task), 1.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass

    async def _process_exited(self, process) -> None:
        if self._ended:
            return
        await self._flush_stderr()
        if self._machine is not None:
            self._end_session(self._machine.ended(process.returncode, list(self._stderr), self._session_id is not None))
        else:
            self._end_session(f"Agent exited (code {process.returncode})", stderr=True)

    async def _connection_lost(self, error: BaseException) -> None:
        process = self._process
        if process is not None:
            try:
                await asyncio.wait_for(asyncio.shield(process.wait()), 2.0)
            except asyncio.TimeoutError:
                pass
            if self._ended:
                return
            if process.returncode is not None:
                await self._process_exited(process)
                return
        self._end_session(_error_message(error), stderr=True)

    def _with_stderr(self, message: str) -> str:
        lines = [line for line in self._stderr if line.strip()]
        if not lines:
            return message
        return f"{message}\n" + "\n".join(lines)

    def _mcp_servers(self, response) -> list[HttpMcpServer]:
        if not self._mcp:
            return []
        capabilities = getattr(
            getattr(response, "agent_capabilities", None), "mcp_capabilities", None
        )
        if not bool(getattr(capabilities, "http", False)):
            self._emit(Notice("this agent cannot reach Candide's tools (no HTTP MCP)"))
            self._preamble, self._news = self._bare_preamble or self._preamble, lambda: ""
            return []
        url, token = self._mcp
        return [
            HttpMcpServer(
                type="http",
                name="candide",
                url=url,
                headers=[HttpHeader(name="Authorization", value=f"Bearer {token}")],
            )
        ]

    def _system_prompt(self) -> SystemPrompt | None:
        if not (self._preamble and self._spec.system_prompt):
            return None
        return SystemPrompt(
            mode="append",
            content=[TextContentBlock(type="text", text=self._preamble)],
        )

    async def _serve(self, process) -> None:
        exit_task = asyncio.get_running_loop().create_task(process.wait())
        try:
            await exit_task
            if not self._stopping:
                await self._process_exited(process)
        finally:
            if not exit_task.done():
                exit_task.cancel()

    def _set_ready(self) -> None:
        if self._ready is not None:
            self._ready.set()

    def _emit(self, event: object) -> None:
        try:
            self._on_event(event)
        except Exception:
            _LOGGER.exception("agent session event callback failed")

    def _end_session(self, message: str, *, stderr: bool = False) -> None:
        if self._ended:
            return
        self._ended = True
        self._resolve_pending(None)
        if stderr:
            message = self._with_stderr(message)
        self._emit(SessionEnded(message))

    def _resolve_pending(self, option_id: str | None) -> None:
        pending, self._pending = self._pending, {}
        self._pending_allow_once.clear()
        self._pending_info.clear()
        self._pending_tool.clear()
        for future in pending.values():
            if not future.done():
                future.set_result(option_id)

    def _auto_answer_pending(self) -> None:
        for ask_id, future in list(self._pending.items()):
            allow = self._pending_allow_once.get(ask_id)
            if allow is not None and not future.done():
                info = self._pending_info.get(ask_id)
                if info is not None:
                    self._emit(PermissionAsk(ask_id, info[0], info[1], True, allow, self._pending_tool.get(ask_id, "")))
                future.set_result(allow)

    def _clear_turn(self) -> None:
        self._turn_task = None
        with self._turn_lock:
            self._turn_running = False

    def _start_turn(self, text: str, files: list[tuple[Path, str]], images: list[PromptImage], goes_on: bool) -> None:
        if self._ended or self._stopping:
            with self._turn_lock:
                self._turn_running = False
            return
        self._turn_task = asyncio.get_running_loop().create_task(
            self._run_turn(text, files, images, goes_on)
        )

    async def _run_turn(self, text: str, files: list[tuple[Path, str]], images: list[PromptImage], goes_on: bool) -> None:
        try:
            stop_reason = await self._do_turn(text, files, images, goes_on)
        except asyncio.CancelledError:
            self._clear_turn()
            raise
        except acp.RequestError as error:
            self._clear_turn()
            if not self._ended:
                self._emit(Notice(_error_message(error)))
                self._emit(TurnEnded("error"))
            return
        except Exception as error:
            self._clear_turn()
            if not self._ended:
                await self._connection_lost(error)
            return
        self._clear_turn()
        if stop_reason is not None and not self._ended:
            self._emit(TurnEnded(stop_reason))

    async def _do_turn(
        self, text: str, files: list[tuple[Path, str]], images: list[PromptImage], goes_on: bool
    ) -> str | None:
        if self._ready is not None:
            await self._ready.wait()
        if self._ended or self._session_id is None or self._conn is None:
            return None
        self._on_prompt(self._session_id, text)
        note = _GO_ON if goes_on and not self.is_command(text) else ""
        blocks = [TextContentBlock(type="text", text=self._prompt_text(text) + note)]
        if not self.is_command(text):
            blocks.extend(self._file_blocks(files))
        elif left := [Path(path).name for path, _selection in files if Path(path).name not in text]:
            self._emit(Notice(f"A command of the agent takes no files: it went without {', '.join(left)}"))
        blocks.extend(self._image_blocks(images))
        response = await self._conn.prompt(session_id=self._session_id, prompt=blocks)
        return response.stop_reason

    def is_command(self, text: str) -> bool:
        """One of the agent's own /commands: it only sees one that comes first, and alone."""
        name = text[1:].split(maxsplit=1)[:1]
        return text.startswith("/") and bool(name) and name[0] in self._commands

    def _prompt_text(self, text: str) -> str:
        if self.is_command(text):
            return text
        news = self._news()
        if (
            self._preamble
            and not self._spec.system_prompt
            and not self._preamble_sent
        ):
            self._preamble_sent = True
            return f"{self._preamble}{news and f'\n\n{news}'}{_PROMPT_MARK}{text}"
        return f"{news}{_NEWS_MARK}{text}" if news else text

    def _file_blocks(self, files: list[tuple[Path, str]]) -> list[ResourceContentBlock]:
        blocks = []
        for path, selection in files:
            target = Path(path)
            if not target.is_absolute():
                target = self._cwd / target
            blocks.append(
                ResourceContentBlock(
                    type="resource_link",
                    name=target.name,
                    uri=target.resolve().as_uri() if self._machine is None else self._machine.uri(target.resolve()),
                    description=selection or None,
                )
            )
        return blocks

    def _image_blocks(self, images: list[PromptImage]) -> list[ImageContentBlock]:
        if images and not self.takes_images:  # pasted before the agent said so
            self._emit(Notice(f"{self._spec.title} takes no pictures: the prompt was sent without them"))
            return []
        return [
            ImageContentBlock(type="image", mime_type=image.mime, data=base64.b64encode(image.data).decode())
            for image in images
        ]

    def prompt(
        self,
        text: str,
        files: list[tuple[Path, str]] = [],
        images: list[PromptImage] = [],
        accepted: Callable[[], None] = lambda: None,
        goes_on: bool = False,
    ) -> None:
        """`accepted()` runs once the agent will get it, before anything it answers. `goes_on`: its turn was stopped for it."""
        loop = self._loop
        if loop is None or loop.is_closed():
            raise RuntimeError("the agent session is not running")
        with self._turn_lock:
            if self._ended or self._stopping:
                raise RuntimeError("the agent session has ended")
            if self._turn_running:
                raise RuntimeError("a turn is already running")
            self._turn_running = True
            self._turns += 1
        accepted()
        try:
            loop.call_soon_threadsafe(self._start_turn, text, list(files), list(images), goes_on)
        except RuntimeError:
            with self._turn_lock:
                self._turn_running = False
            raise RuntimeError("the agent session is not running") from None

    def answer(self, ask_id: int, option_id: str | None) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._answer_on_loop, ask_id, option_id)
        except RuntimeError:
            pass

    def _answer_on_loop(self, ask_id: int, option_id: str | None) -> None:
        future = self._pending.pop(ask_id, None)
        self._pending_allow_once.pop(ask_id, None)
        self._pending_info.pop(ask_id, None)
        self._pending_tool.pop(ask_id, None)
        if future is not None and not future.done():
            future.set_result(option_id)

    def cancel(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._start_cancel)
        except RuntimeError:
            pass

    @property
    def turns(self) -> int:
        """Given so far: the last one's number."""
        return self._turns

    def interrupt(self, turn: int) -> None:
        """Ends that turn, and none that began meanwhile."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(RuntimeError):
            asyncio.run_coroutine_threadsafe(self._interrupt(turn), loop)

    async def _interrupt(self, turn: int) -> None:
        if self._ready is not None:
            await self._ready.wait()
        if self._turn_running and self._turns == turn:
            await self._cancel()

    def _start_cancel(self) -> None:
        asyncio.get_running_loop().create_task(self._cancel())

    async def _cancel(self) -> None:
        if self._ended:
            return
        self._resolve_pending(None)
        conn, session_id = self._conn, self._session_id
        if conn is None or session_id is None:
            return
        try:
            await conn.cancel(session_id=session_id)
        except Exception:
            pass

    def stop(self) -> None:
        self._stopping = True
        loop = self._loop
        thread = self._thread
        if loop is not None and not loop.is_closed():
            if threading.current_thread() is thread:
                self._stopping_itself = True
                loop.create_task(self._internal_stop())
                return
            if self._stopping_itself:  # its loop may have ended: it would never run what is asked of it
                if thread is not None:
                    thread.join(15)
                return
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(10)
            except Exception:
                pass
            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
            if thread is not None:
                thread.join(5)

    async def _internal_stop(self) -> None:
        await self._shutdown()
        asyncio.get_running_loop().stop()

    async def _shutdown(self) -> None:
        self._stopping = True
        self._end_session("Session stopped")
        task = self._turn_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        main = self._main_task
        if main is not None and not main.done():
            main.cancel()
            with contextlib.suppress(BaseException):
                await main

    def _on_update(self, update: object) -> None:
        if self._ended:
            return
        if isinstance(update, AgentMessageChunk):
            self._emit(MessageChunk(_content_text(update.content)))
        elif isinstance(update, AgentThoughtChunk):
            self._emit(ThoughtChunk(_content_text(update.content)))
        elif isinstance(update, UserMessageChunk):
            text = _content_text(update.content)
            if not self._spec.system_prompt:
                text = text.rpartition(_PROMPT_MARK)[2]  # the first one starts with the preamble
            if text.startswith(GAINED):
                text = text.rpartition(_NEWS_MARK)[2]
            if text := text.removesuffix(_GO_ON):
                self._emit(UserMessage(text))
        elif isinstance(update, (ToolCallStart, ToolCallProgress)):
            call = _tool_call(self._tool_calls, update)
            self._emit(call if self._machine is None else _with_paths(call, self._machine.here))
        elif isinstance(update, ConfigOptionUpdate):
            self._show_options(options_of(update.config_options))
        elif isinstance(update, CurrentModeUpdate):
            self._show_options(with_mode(self._options, update.current_mode_id))
        elif (event := status_event(update)) is not None:
            if isinstance(event, Commands):
                self._commands = frozenset(command.name for command in event.commands)
            self._emit(event)

    def _on_message(self, message) -> None:
        """Every raw message, for the one the protocol library has no handler for."""
        quota = quota_of(message.message)
        if quota is not None and not self._ended:
            self._emit(quota)

    def _show_options(self, options: tuple[Option, ...]) -> None:
        self._options = options
        self._emit(OptionsChanged(options))

    def set_option(self, option_id: str, value: str | bool) -> None:
        """Any thread. The answer is an OptionsChanged, with the old value when the agent refuses."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with contextlib.suppress(RuntimeError):
            asyncio.run_coroutine_threadsafe(self._set_option(option_id, value), loop)

    async def _set_option(self, option_id: str, value: str | bool) -> None:
        if self._ended or self._conn is None or self._session_id is None:
            return
        try:
            answer = await self._conn.set_config_option(
                config_id=option_id, session_id=self._session_id, value=value
            )
        except Exception as error:
            self._emit(Notice(_error_message(error)))
            self._show_options(self._options)
        else:
            picked = next((option.category for option in self._options if option.id == option_id), "")
            self._show_options(options_of(answer.config_options))
            self._on_picked(picked, value)

    async def _permission(
        self, tool_call: ToolCallUpdate, options: list[PermissionOption]
    ) -> RequestPermissionResponse:
        if self._ended or self._stopping:
            return RequestPermissionResponse(
                outcome=DeniedOutcome(outcome="cancelled")
            )
        ask_id = self._asks + 1
        self._asks = ask_id
        announced = self._tool_calls.get(tool_call.tool_call_id, {})
        title = tool_call.title or announced.get("title") or "permission request"
        offered = tuple(
            (option.option_id, option.name, option.kind) for option in options
        )
        allow_once = next(
            (option.option_id for option in options if option.kind == "allow_once"),
            None,
        )
        if self._auto and allow_once is not None:
            self._emit(PermissionAsk(ask_id, title, offered, True, allow_once, tool_call.tool_call_id))
            return RequestPermissionResponse(
                outcome=AllowedOutcome(outcome="selected", option_id=allow_once)
            )
        future = asyncio.get_running_loop().create_future()
        self._pending[ask_id] = future
        self._pending_allow_once[ask_id] = allow_once
        self._pending_info[ask_id] = (title, offered)
        self._pending_tool[ask_id] = tool_call.tool_call_id
        self._emit(PermissionAsk(ask_id, title, offered, False, None, tool_call.tool_call_id))
        try:
            chosen = await future
        finally:
            self._pending.pop(ask_id, None)
            self._pending_allow_once.pop(ask_id, None)
            self._pending_info.pop(ask_id, None)
            self._pending_tool.pop(ask_id, None)
        if chosen is None:
            return RequestPermissionResponse(
                outcome=DeniedOutcome(outcome="cancelled")
            )
        return RequestPermissionResponse(
            outcome=AllowedOutcome(outcome="selected", option_id=chosen)
        )

    def _inside(self, path: str) -> Path:
        if self._machine is not None:  # its files are there
            raise acp.RequestError.resource_not_found(path)
        if is_network_path(path):  # asked of the disk, it would tell that computer who the user is
            raise acp.RequestError.resource_not_found(path)
        target = (self._cwd / path).resolve()
        if not target.is_relative_to(self._cwd.resolve()):
            raise acp.RequestError.resource_not_found(str(path))
        return target

    def _write_text(self, path: str, text: str) -> WriteTextFileResponse:
        """The agent asks for the permission itself, before. Git's own files are refused: a hook
        written here would run outside the sandbox an agent may have."""
        target = self._inside(path)
        if self._ended or self._stopping:
            raise _write_error("the session has ended")
        named_git = ".git" in (part.lower() for part in target.relative_to(self._cwd.resolve()).parts)
        if named_git or target.is_relative_to((self._cwd / ".git").resolve()):  # it may be a link
            raise _write_error(f"{path} is one of Git's own files")
        try:
            written = self._write_file(target, text, self._seen.get(target))
            if written is None:
                target.parent.mkdir(parents=True, exist_ok=True)
                save_text(target, text)
        except (OSError, UnicodeEncodeError) as error:
            raise _write_error(f"Cannot write {path}: {error}") from error
        if written is False:
            raise _write_error(f"{path} changed since you read it: the user is editing it. Read it again")
        self._seen[target] = text.replace("\r\n", "\n")
        return WriteTextFileResponse()

    def _read_text(self, path: str, line: int | None, limit: int | None):
        target = self._inside(path)
        text = self._read_file(target)
        if text is None:
            try:
                with target.open("r", encoding="utf-8", newline="") as file:
                    text = file.read()
            except (OSError, UnicodeDecodeError) as error:
                raise acp.RequestError.resource_not_found(str(target)) from error
        self._seen[target] = text.replace("\r\n", "\n")
        if line is not None or limit is not None:
            split = text.split("\n")
            lines = [part + "\n" for part in split[:-1]] + [split[-1]]
            start = max((line or 1) - 1, 0)
            end = start + limit if limit is not None else None
            text = "".join(lines[start:end])
        return ReadTextFileResponse(content=text)


def _write_error(message: str) -> acp.RequestError:
    return acp.RequestError(-32603, message)


def _can_see(response) -> bool:
    capabilities = getattr(getattr(response, "agent_capabilities", None), "prompt_capabilities", None)
    return bool(getattr(capabilities, "image", False))


def _can_load(response) -> bool:
    return bool(getattr(getattr(response, "agent_capabilities", None), "load_session", False))


def _content_text(content: object) -> str:
    return getattr(content, "text", None) or ""


def _item_field(item: object, name: str, default=None):
    return getattr(item, name, default)


def _tool_call(state: dict[str, dict[str, Any]], update: object) -> ToolCall:
    call_id = _item_field(update, "tool_call_id", "") or ""
    previous = state.get(call_id, {})
    title = _item_field(update, "title", None) or previous.get("title", "")
    kind = _item_field(update, "kind", None) or previous.get("kind", "")
    status = _item_field(update, "status", None) or previous.get("status", "")
    content = _item_field(update, "content", None)
    diffs = (
        _diffs(content) if content is not None else previous.get("diffs", ())
    )
    locations = _item_field(update, "locations", None)
    location_paths = (
        tuple(
            path
            for location in locations
            if (path := _item_field(location, "path", ""))
        )
        if locations is not None
        else previous.get("location_paths", ())
    )
    paths = tuple(dict.fromkeys((*location_paths, *(diff.path for diff in diffs))))
    raw = _item_field(update, "raw_input", None)
    said = raw if isinstance(raw, dict) else {}
    command = _command_of(said.get("command")) if kind == "execute" else ""
    command = command or previous.get("command", "")
    description = said.get("description") if isinstance(said.get("description"), str) else previous.get("description", "")
    output = _output(content) if content is not None and command else previous.get("output", "")
    state[call_id] = {
        "title": title,
        "kind": kind,
        "status": status,
        "diffs": diffs,
        "location_paths": location_paths,
        "command": command,
        "description": description,
        "output": output,
    }
    return ToolCall(call_id, title, kind, status, paths, diffs, command, description, output)


def _command_of(said: object) -> str:
    """A shell's line, or a program and its arguments."""
    if isinstance(said, str):
        return said
    return shlex.join(part for part in said if isinstance(part, str)) if isinstance(said, list) else ""


_MOST_OUTPUT = 20_000  # letters kept of the end; simplify: the chat is drawn again whole, and a build's log would hold it


def _output(content: object) -> str:
    """The text a tool call's content gives, without the fence an adapter puts around it."""
    texts = [_content_text(_item_field(item, "content", None)) for item in content or [] if _item_field(item, "type", None) == "content"]
    text = _unfenced("\n".join(each for each in texts if each))
    return text if len(text) <= _MOST_OUTPUT else "\u2026" + text[-_MOST_OUTPUT:]


def _unfenced(text: str) -> str:
    lines = text.strip("\n").split("\n")
    fence = lines[0][: len(lines[0]) - len(lines[0].lstrip("`"))]
    if len(lines) >= 2 and len(fence) >= 3 and lines[-1].strip() == fence:
        return "\n".join(lines[1:-1])
    return text


def _with_paths(call: ToolCall, shown: Callable[[str], str]) -> ToolCall:
    diffs = tuple(replace(diff, path=shown(diff.path)) for diff in call.diffs)
    return replace(call, paths=tuple(map(shown, call.paths)), diffs=diffs)


def _diffs(content: object) -> tuple[Diff, ...]:
    diffs = []
    for item in content or []:
        if _item_field(item, "type", None) != "diff":
            continue
        diffs.append(
            Diff(
                _item_field(item, "path", ""),
                _item_field(item, "old_text", None),
                _item_field(item, "new_text", ""),
            )
        )
    return tuple(diffs)


def _error_message(error: BaseException) -> str:
    message = str(error).strip()
    return message or type(error).__name__
