from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import os
import pathlib
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from lsprotocol import types
from pygls.lsp.client import LanguageClient
from pygls.uris import from_fs_path, to_fs_path

from candide.core.code_model import Completion
from candide.core.location import Location, Position, Range

_LOGGER = logging.getLogger(__name__)

_REQUEST_TIMEOUT = 10.0
_NOTIFY_TIMEOUT = 5.0


@dataclass(frozen=True)
class Diagnostic:
    range: Range
    severity: str
    message: str


class _Client(LanguageClient):
    def __init__(self, session: LspSession, generation: int):
        super().__init__("candide", "0.1")
        self.session = session
        self.generation = generation

    async def server_exit(self, server: asyncio.subprocess.Process):
        self.session._server_exited(server)


class LspSession:
    """A language server session.

    Callbacks run on the session's loop thread; do not call back into the
    session from them.
    """

    def __init__(
        self,
        command: list[str],
        root: pathlib.Path,
        settings: dict,
        on_diagnostics: Callable[[str, int | None, list[Diagnostic]], None],
        on_status: Callable[[str], None],
    ):
        self._command = list(command)
        self._root = pathlib.Path(root).resolve()
        self._settings = dict(settings)
        self._on_diagnostics = on_diagnostics
        self._on_status = on_status
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._client: _Client | None = None
        self._connecting: _Client | None = None
        self._started = threading.Event()
        self._lock = threading.Lock()
        self._connect_future: concurrent.futures.Future | None = None
        self._status_reported = False
        self._stopping = False
        self._generation = 0
        self._documents: dict[str, tuple[str, str, int]] = {}
        self._documents_lock = threading.Lock()
        self._sent_to: dict[str, tuple[int, str, int]] = {}

    def start(self) -> None:
        self._start_loop()
        self._connect_if_needed()

    def stop(self) -> None:
        self._stopping = True
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(10)
            except Exception:
                _LOGGER.exception("language server did not shut down cleanly")
        future = self._connect_future
        if future is not None:
            future.cancel()
        if self._loop is not None and not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(5)
        self._thread = None
        self._loop = None
        self._client = None
        self._stopping = False

    def open(self, path: str, language: str, text: str, version: int) -> None:
        self._remember(path, language, text, version)
        self._connect_if_needed()
        client = self._client
        if client is not None:
            self._open_document(client, path, language, text, version)

    def change(self, path: str, text: str, version: int) -> None:
        self._remember_text(path, text, version)
        client = self._client
        if client is not None:
            with self._documents_lock:
                mark = self._sent_to.get(path)
                if mark is not None and mark[0] == client.generation:
                    self._sent_to[path] = (client.generation, text, version)
        uri = self._uri(path)
        self._notify(
            lambda client: client.text_document_did_change(
                types.DidChangeTextDocumentParams(
                    text_document=types.VersionedTextDocumentIdentifier(
                        uri=uri, version=version
                    ),
                    content_changes=[
                        types.TextDocumentContentChangeWholeDocument(text=text)
                    ],
                )
            )
        )

    def close(self, path: str) -> None:
        with self._documents_lock:
            self._documents.pop(path, None)
            self._sent_to.pop(path, None)
        uri = self._uri(path)
        self._notify(
            lambda client: client.text_document_did_close(
                types.DidCloseTextDocumentParams(
                    text_document=types.TextDocumentIdentifier(uri=uri)
                )
            )
        )

    def definition(self, loc: Location) -> list[Location]:
        params = types.DefinitionParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )
        result = self._request(
            lambda client: client.text_document_definition_async(params), None
        )
        return _locations(result, self._path)

    def hover(self, loc: Location) -> str | None:
        params = types.HoverParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )
        hover = self._request(
            lambda client: client.text_document_hover_async(params), None
        )
        return _hover_text(hover) if hover is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        params = types.CompletionParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
            context=types.CompletionContext(
                trigger_kind=types.CompletionTriggerKind.Invoked
            ),
        )
        result = self._request(
            lambda client: client.text_document_completion_async(params), None
        )
        if result is None:
            return []
        items = result.items if isinstance(result, types.CompletionList) else result
        return [_completion(item) for item in items]

    def _start_loop(self) -> None:
        if self._thread is not None:
            return
        self._started.clear()
        self._thread = threading.Thread(
            target=self._run, name="candide-lsp", daemon=True
        )
        self._thread.start()
        if not self._started.wait(5):
            _LOGGER.warning("language server loop did not start")

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._started.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def _connect_if_needed(self) -> None:
        if self._client is not None:
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        if not self._lock.acquire(timeout=5):
            return
        try:
            if self._client is not None:
                return
            future = asyncio.run_coroutine_threadsafe(self._connect(), loop)
            self._connect_future = future
            future.result(30)
        except Exception:
            if not self._stopping:
                _LOGGER.exception("language server did not start")
        finally:
            self._connect_future = None
            self._lock.release()

    async def _connect(self) -> None:
        self._generation += 1
        client = _Client(self, self._generation)
        self._connecting = client

        def diagnostics(params):
            self._diagnostics(params)

        def configuration(params):
            return self._configuration(params)

        client.feature("textDocument/publishDiagnostics")(diagnostics)
        client.feature("workspace/configuration")(configuration)
        try:
            await client.start_io(*self._command)
            await client.initialize_async(self._initialize_params())
            client.initialized(types.InitializedParams())
            if self._stopping:
                await self._discard(client)
                return
        except Exception as error:
            await self._discard(client)
            self._report_unavailable(error)
            return
        finally:
            if self._connecting is client:
                self._connecting = None
        self._client = client
        self._status_reported = False
        self._send_every_open(client)

    def _remember(self, path: str, language: str, text: str, version: int) -> None:
        with self._documents_lock:
            self._documents[path] = (language, text, version)

    def _remember_text(self, path: str, text: str, version: int) -> None:
        with self._documents_lock:
            language, _, _ = self._documents.get(path, ("", "", 0))
            self._documents[path] = (language, text, version)

    def _send_every_open(self, client: _Client) -> None:
        with self._documents_lock:
            documents = list(self._documents.items())
        for path, (language, text, version) in documents:
            self._send_open(client, path, language, text, version)

    def _send_open(
        self, client: _Client, path: str, language: str, text: str, version: int
    ) -> None:
        with self._documents_lock:
            if path not in self._documents:
                return
            if self._sent_to.get(path, (None,))[0] == client.generation:
                return
            self._sent_to[path] = (client.generation, text, version)
        self._did_open(client, path, language, text, version)

    def _open_document(
        self, client: _Client, path: str, language: str, text: str, version: int
    ) -> None:
        with self._documents_lock:
            if path not in self._documents:
                return
            mark = self._sent_to.get(path)
            if mark == (client.generation, text, version):
                return
            reopened = mark is not None and mark[0] == client.generation
            self._sent_to[path] = (client.generation, text, version)
        if reopened:
            self._did_close(client, path)
        self._did_open(client, path, language, text, version)

    def _did_open(
        self, client: _Client, path: str, language: str, text: str, version: int
    ) -> None:
        uri = self._uri(path)
        self._deliver(
            client,
            lambda opened: opened.text_document_did_open(
                types.DidOpenTextDocumentParams(
                    text_document=types.TextDocumentItem(
                        uri=uri, language_id=language, version=version, text=text
                    )
                )
            ),
        )

    def _did_close(self, client: _Client, path: str) -> None:
        uri = self._uri(path)
        self._deliver(
            client,
            lambda closed: closed.text_document_did_close(
                types.DidCloseTextDocumentParams(
                    text_document=types.TextDocumentIdentifier(uri=uri)
                )
            ),
        )

    def _initialize_params(self) -> types.InitializeParams:
        root_uri = pathlib.Path(self._root).as_uri()
        return types.InitializeParams(
            process_id=os.getpid(),
            root_uri=root_uri,
            root_path=str(self._root),
            capabilities=types.ClientCapabilities(
                workspace=types.WorkspaceClientCapabilities(
                    configuration=True, workspace_folders=True
                ),
                text_document=types.TextDocumentClientCapabilities(
                    synchronization=types.TextDocumentSyncClientCapabilities(
                        dynamic_registration=False
                    ),
                    definition=types.DefinitionClientCapabilities(link_support=True),
                    hover=types.HoverClientCapabilities(
                        content_format=[
                            types.MarkupKind.Markdown,
                            types.MarkupKind.PlainText,
                        ]
                    ),
                    completion=types.CompletionClientCapabilities(
                        completion_item=types.ClientCompletionItemOptions(
                            snippet_support=False
                        )
                    ),
                ),
            ),
            initialization_options=dict(self._settings),
            workspace_folders=[
                types.WorkspaceFolder(uri=root_uri, name=self._root.name)
            ],
        )

    def _configuration(self, params: types.ConfigurationParams) -> list:
        return [self._section(item.section) for item in params.items]

    def _section(self, section: str | None):
        if section is None:
            return dict(self._settings)
        value = self._settings
        for part in section.split("."):
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        return value

    def _diagnostics(self, params: types.PublishDiagnosticsParams) -> None:
        path = self._path(params.uri)
        items = [
            Diagnostic(_range(item), _severity(item.severity), item.message)
            for item in params.diagnostics
        ]
        try:
            self._on_diagnostics(path, params.version, items)
        except Exception:
            _LOGGER.exception("diagnostics callback failed")

    def _server_exited(self, server: asyncio.subprocess.Process) -> None:
        self._client = None
        if not self._stopping:
            self._report_unavailable(f"server exited with code {server.returncode}")

    def _report_unavailable(self, reason: object) -> None:
        if self._status_reported or self._stopping:
            return
        self._status_reported = True
        message = f"python language server unavailable: {reason}"
        try:
            self._on_status(message)
        except Exception:
            _LOGGER.exception("language server status callback failed")

    async def _discard(self, client: _Client) -> None:
        # pygls keeps its subprocess private and offers no accessor.
        server = client._server
        if server is not None and server.returncode is None:
            server.kill()
            await server.wait()
        else:
            try:
                await asyncio.wait_for(client.stop(), 2)
            except Exception:
                pass

    async def _shutdown(self) -> None:
        connecting, self._connecting = self._connecting, None
        if connecting is not None:
            await self._discard(connecting)
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await asyncio.wait_for(client.shutdown_async(None), 3)
            client.exit(None)
        except Exception:
            pass
        try:
            await asyncio.wait_for(client.stop(), 3)
        except Exception:
            server = client._server
            if server is not None and server.returncode is None:
                server.kill()
                await server.wait()

    def _request(self, make: Callable[[_Client], Awaitable], default):
        client = self._client
        loop = self._loop
        if client is None or loop is None:
            return default
        future = asyncio.run_coroutine_threadsafe(make(client), loop)
        try:
            return future.result(_REQUEST_TIMEOUT)
        except concurrent.futures.TimeoutError:
            future.cancel()
            _LOGGER.warning("language server request timed out")
        except Exception:
            _LOGGER.exception("language server request failed")
        return default

    def _notify(self, action: Callable[[_Client], None]) -> None:
        client = self._client
        if client is not None:
            self._deliver(client, action)

    def _deliver(self, client: _Client, action: Callable[[_Client], None]) -> None:
        if threading.current_thread() is self._thread:
            try:
                action(client)
            except Exception:
                _LOGGER.exception("language server notification failed")
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        async def send() -> None:
            action(client)

        try:
            asyncio.run_coroutine_threadsafe(send(), loop).result(_NOTIFY_TIMEOUT)
        except Exception:
            _LOGGER.exception("language server notification failed")

    def _uri(self, path: str) -> str:
        candidate = pathlib.Path(path)
        if not candidate.is_absolute():
            candidate = self._root / candidate
        return from_fs_path(str(candidate))

    def _path(self, uri: str) -> str:
        path = to_fs_path(uri)
        if path is None:
            return uri
        try:
            return pathlib.Path(path).relative_to(self._root).as_posix()
        except ValueError:
            return pathlib.Path(path).as_posix()


def _position(position: types.Position) -> Position:
    return Position(position.line, position.character)


def _range(item: types.Diagnostic) -> Range:
    return Range(_position(item.range.start), _position(item.range.end))


def _severity(severity: types.DiagnosticSeverity | int | None) -> str:
    try:
        value = types.DiagnosticSeverity(severity)
    except ValueError:
        return "info"
    return {
        types.DiagnosticSeverity.Error: "error",
        types.DiagnosticSeverity.Warning: "warning",
        types.DiagnosticSeverity.Information: "info",
        types.DiagnosticSeverity.Hint: "hint",
    }[value]


def _locations(result, to_path: Callable[[str], str]) -> list[Location]:
    if result is None:
        return []
    items = result if isinstance(result, (list, tuple)) else [result]
    locations = []
    for item in items:
        if isinstance(item, types.LocationLink):
            uri, span = item.target_uri, item.target_selection_range
        else:
            uri, span = item.uri, item.range
        locations.append(
            Location(to_path(uri), Range(_position(span.start), _position(span.end)))
        )
    return locations


def _hover_text(hover: types.Hover) -> str:
    contents = hover.contents
    if isinstance(contents, str):
        return contents
    if isinstance(contents, types.MarkupContent):
        return contents.value
    if not isinstance(contents, (list, tuple)):
        return str(getattr(contents, "value", contents))
    parts = []
    for item in contents:
        if isinstance(item, types.MarkupContent):
            parts.append(item.value)
        elif isinstance(item, str):
            parts.append(item)
        else:
            parts.append(str(getattr(item, "value", item)))
    return "\n".join(parts)


def _completion(item: types.CompletionItem) -> Completion:
    edit = item.text_edit
    insert = getattr(edit, "new_text", None) or item.insert_text or item.label
    return Completion(label=item.label, insert=insert, detail=item.detail or "")
