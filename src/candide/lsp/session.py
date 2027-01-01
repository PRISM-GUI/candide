from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import os
import pathlib
import threading
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass

import attrs
from lsprotocol import types
from pygls.exceptions import JsonRpcException
from pygls.lsp.client import LanguageClient
from pygls.protocol import default_converter
from pygls.uris import from_fs_path, to_fs_path

from candide.core.code_model import (
    Call,
    Change,
    CodeAction,
    Coloured,
    CommandError,
    Completion,
    FileChange,
    HierarchyItem,
    Hint,
    Kin,
    RENAME_COMMANDS,
    RenameError,
    ServerCommand,
    Signature,
    Symbol,
    TextEdit,
    Unavailable,
)
from candide.core.location import Location, Position, Range
from candide.core.notebook import is_notebook
from candide.core.notebook_places import NotebookPlaces, in_json
from candide.core.process_group import OWN_GROUP, own_group, signal_group
from candide.lsp.class_bases import class_bases
from candide.lsp.text_change import text_change

_LOGGER = logging.getLogger(__name__)
_UNREAD = "invalid AST"  # clangd's word, when the command of a file is one it cannot follow

_REQUEST_TIMEOUT = 10.0
_CONTENT_MODIFIED = -32801  # LSPErrorCodes.ContentModified
_ASKED_AGAIN_AFTER = (0.1, 0.4, 1.5)  # seconds: a server may take its copy of a file anew several times while it starts
_SIGNATURE = 12  # characters: a shorter detail, a type or a module, is read whole in the list
_MOST_NOTE = 200  # characters of what a function says of itself
_KILL_SECONDS = 2.0
_FIRST_LOOK_SECONDS = 120.0  # a server has read a large project by then
# prepare and relation are two requests; the headless commands wait 20 s at most
_HIERARCHY_TIMEOUT = 20.0
_READING_SECONDS, _READING_PAUSE = 6.0, 0.25  # a server that just started reads the project first
_MOST_READING_SECONDS = 30.0
_ORGANIZE_IMPORTS = "source.organizeImports"
_MOST_NESTED = 500  # ranges one round the other
_INDEX_PROGRESS = ("backgroundIndexProgress", "rustAnalyzer/")  # how clangd and rust-analyzer name theirs
_CACHE_PRIMING = "cachePriming"  # the last work rust-analyzer names before it knows the project


@dataclass(frozen=True)
class Diagnostic:
    range: Range
    severity: str
    message: str
    code: str = ""  # the server's name for this kind of problem
    notes: tuple[str, ...] = ()  # "path:line:column: note: text", as a compiler writes them


_NOTEBOOK_FILTERS = (
    ("notebookType", types.NotebookDocumentFilterNotebookType),
    ("scheme", types.NotebookDocumentFilterScheme),
    ("pattern", types.NotebookDocumentFilterPattern),
)


def _converter():
    converter = default_converter()

    def structure_notebook(value, _type):
        if not isinstance(value, dict):
            return value
        filter_class = next(cls for key, cls in _NOTEBOOK_FILTERS if key in value)
        return converter.structure(value, filter_class)

    # lsprotocol has no hook for the optional notebook of a cells-only
    # notebookSelector (valid LSP), which made `initialize` fail.
    converter.register_structure_hook(
        attrs.fields(types.NotebookDocumentFilterWithCells).notebook.type,
        structure_notebook,
    )
    # lsprotocol takes a code action that has a command for the command itself.
    converter.register_structure_hook(
        types.Command | types.CodeAction,
        lambda value, _type: converter.structure(
            value, types.Command if isinstance(value.get("command"), str) else types.CodeAction
        ),
    )
    return converter


# Some servers end when one of these is refused. Every change of a file is sent, asked for or not; a question of the server gets no choice.
_OFFERED_BY = {types.WORKSPACE_SYMBOL: "workspace_symbol_provider", types.WORKSPACE_EXECUTE_COMMAND: "execute_command_provider"}
_ACCEPTED = ("window/workDoneProgress/create", "client/registerCapability", "client/unregisterCapability", "window/showMessageRequest",
             "workspace/diagnostic/refresh", "workspace/semanticTokens/refresh", "workspace/inlayHint/refresh", "workspace/codeLens/refresh")


class _Client(LanguageClient):
    def __init__(self, session: LspSession, generation: int):
        super().__init__("candide", "0.1", converter_factory=_converter)
        self.session = session
        self.generation = generation

    async def server_exit(self, server: asyncio.subprocess.Process):
        self.session._server_exited(server)


async def _kill(server: asyncio.subprocess.Process) -> None:
    """The whole group: basedpyright's command only starts node, and until Python 3.13 wait()
    also waits for the pipes such a child keeps open (on Windows it still may: so the limit)."""
    signal_group(server, kill=True)
    try:
        await asyncio.wait_for(server.wait(), _KILL_SECONDS)
    except asyncio.TimeoutError:
        _LOGGER.warning("a language server's children outlived it")


class _Places:
    """The project's names for the files of a server's answers, and the places in them: `a.ipynb#1` is the second cell with
    code of a notebook, whose lines it counts from the cell's first."""

    def __init__(self, root: pathlib.Path):
        self._root = root
        self._notebooks = NotebookPlaces()

    def __call__(self, uri: str) -> str:
        path = to_fs_path(uri)
        if path is None:
            return uri
        try:
            return pathlib.Path(path).relative_to(self._root).as_posix()
        except ValueError:
            return pathlib.Path(path).as_posix()

    def cell(self, uri: str) -> int | None:
        """The number of the notebook's cell that it names."""
        address, _, cell = uri.partition("#")
        return int(cell) if is_notebook(address) and cell.isascii() and cell.isdigit() else None

    def location(self, uri: str, span: types.Range) -> Location:
        """The file's beginning, for a cell that is not in it any more."""
        path, at = self(uri), Range(_position(span.start), _position(span.end))
        if (cell := self.cell(uri)) is not None:
            at = self._notebooks.in_file(self._root / path, cell, at) or Range(Position(0, 0), Position(0, 0))
        return Location(path, at)

    def edit(self, uri: str, item: types.TextEdit) -> TextEdit:
        path, at = self(uri), Range(_position(item.range.start), _position(item.range.end))
        if (cell := self.cell(uri)) is None:
            return TextEdit(path, at, item.new_text)
        if (inside := self._notebooks.in_file(self._root / path, cell, at)) is None:
            raise RenameError(f"{path} changed meanwhile: try again")
        return TextEdit(path, inside, in_json(item.new_text))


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
        language: str = "python",
        cannot: Collection[str] = (),
        environment: Mapping[str, str] | None = None,
        on_crash: Callable[[LspSession, int | None], None] | None = None,
        on_unread: Callable[[str], None] = lambda path: None,
    ):
        """Both told on this session's thread. `on_crash`: a server that answered ended by itself, with this exit code. `on_unread`: the
        server could make nothing of this file, and answers no question about it."""
        self._command = list(command)
        self._on_crash = on_crash
        self._environment = dict(environment or {})  # besides Candide's own
        self._cannot = frozenset(cannot)  # LSP methods never to send
        self._root = pathlib.Path(root).resolve()
        self._path = _Places(self._root)
        self._settings = dict(settings)
        self._configured: dict[str, dict] = {}
        self._language = language
        self._on_diagnostics = on_diagnostics
        self._on_status = on_status
        self._on_unread = on_unread
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._client: _Client | None = None
        self._connecting: _Client | None = None
        self._capabilities: types.ServerCapabilities | None = None
        self._hierarchy_timeout = _HIERARCHY_TIMEOUT
        self._started = threading.Event()
        self._connected = threading.Event()
        self._decided = threading.Event()  # it is connected, or will not be
        self.refusal = ""  # why it will not be
        self._started_at = 0.0  # when the running server was started
        self._open_tokens: set[str] = set()  # the work it reports that is not done yet
        self._primed = False  # rust-analyzer has read the project: its cachePriming ended
        self._connect_future: asyncio.Task | None = None
        self._status_reported = False
        self._stopping = False
        self._generation = 0
        self._documents: dict[str, tuple[str, str, int]] = {}
        self._documents_lock = threading.RLock()
        self._sent_to: dict[str, tuple[int, str, int]] = {}
        self._published: dict[str, list[types.Diagnostic]] = {}
        self._one_command = asyncio.Lock()
        self._command_edits: list[types.WorkspaceEdit] | None = None  # of the command under way
        self._pending: list[tuple[concurrent.futures.Future, object]] = []
        self._pending_lock = threading.Lock()

    def start(self) -> None:
        self._start_loop()
        self._start_connect()

    def wait_connected(self, timeout: float) -> bool:
        """False at once for one that cannot start."""
        self._decided.wait(timeout)
        return self._connected.is_set()

    @property
    def indexing(self) -> bool:
        """The server reports work of its own that is not done yet: clangd's background indexing, rust-analyzer's
        reading of the project, which it tells with several tokens at once."""
        return bool(self._open_tokens)

    @property
    def settling(self) -> bool:
        """It starts, or still reads the project: an answer may miss things. Not one that failed to start."""
        return bool(self._open_tokens) or not (self._connected.is_set() or self._status_reported or self._stopping)

    def stop(self) -> None:
        self._stopping = True
        self._connected.clear()
        self._decided.set()
        self._open_tokens.clear()
        self._primed = False
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(10)
            except Exception:
                _LOGGER.exception("language server did not shut down cleanly")
        future = self._connect_future
        if future is not None and self._loop is not None and not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(future.cancel)
            except RuntimeError:
                pass
        if self._loop is not None and not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass
        if self._thread is not None:
            self._thread.join(5)
        self._resolve_pending()
        self._thread = None
        self._loop = None
        self._client = None
        self._published.clear()
        self._stopping = False

    def open(self, path: str, language: str, text: str, version: int) -> None:
        self._remember(path, language, text, version)
        self._start_connect()
        client = self._client
        if client is not None:
            self._open_document(client, path, language, text, version)

    def change(self, path: str, text: str, version: int) -> None:
        with self._documents_lock:  # to the end: a server that follows edits needs them in this order
            self._remember_text(path, text, version)
            if (client := self._client) is None:
                return
            language, before = self._documents[path][0], self._sent_to.get(path)
            if before is None or before[0] != client.generation:  # its opening comes: of this text then
                self._open_document(client, path, language, text, version)
                return
            self._sent_to[path] = (client.generation, text, version)
            change = text_change(before[1], text) if self._follows_edits() else types.TextDocumentContentChangeWholeDocument(text=text)
            document = types.VersionedTextDocumentIdentifier(uri=self._uri(path), version=version)
            self._deliver(client, lambda client: client.text_document_did_change(types.DidChangeTextDocumentParams(document, [change])))

    def read_again(self, path: str) -> None:
        """For clangd, which goes on thinking that a header it did not find is not there: a document that opens again is read anew."""
        with self._documents_lock:
            client, sent = self._client, self._sent_to.get(path)
            if client is not None and sent is not None and sent[0] == client.generation:
                self._did_close(client, path)
                self._did_open(client, path, self._documents[path][0], sent[1], sent[2])

    def _follows_edits(self) -> bool:
        sync = self._capabilities and self._capabilities.text_document_sync
        kind = sync.change if isinstance(sync, types.TextDocumentSyncOptions) else sync
        return kind == types.TextDocumentSyncKind.Incremental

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
        # pyright drops a file closed before its first look at the project ended, and never finds a
        # reference in it again. A created file makes it look again.
        starting = time.monotonic() - self._started_at < _FIRST_LOOK_SECONDS
        if starting and (self._root / path).is_file():
            self.files_changed({path: "Created"})

    def files_changed(self, kinds: dict[str, str]) -> None:
        """Files changed on disk, each "Created", "Changed" or "Deleted": servers read a file that is not open once, then wait for this."""
        if types.WORKSPACE_DID_CHANGE_WATCHED_FILES in self._cannot:
            return
        params = types.DidChangeWatchedFilesParams(
            changes=[types.FileEvent(uri=self._uri(path), type=types.FileChangeType[kind]) for path, kind in kinds.items()]
        )
        self._notify(lambda client: client.workspace_did_change_watched_files(params))

    def configure(self, settings: dict[str, dict]) -> None:
        """Settings the server learns while it runs, added to those of before; one that starts anew is told them all."""
        with self._documents_lock:
            for name, value in settings.items():
                self._configured[name] = {**self._configured.get(name, {}), **value}
        self._notify(lambda client: client.workspace_did_change_configuration(types.DidChangeConfigurationParams(settings=settings)))

    def saved(self, path: str) -> None:
        """Some servers look for more once a file is saved: rust-analyzer runs cargo check."""
        params = types.DidSaveTextDocumentParams(types.TextDocumentIdentifier(uri=self._uri(path)))
        if self._wants_saves():
            self._notify(lambda client: client.text_document_did_save(params))

    def _wants_saves(self) -> bool:
        sync = self._capabilities and self._capabilities.text_document_sync
        return isinstance(sync, types.TextDocumentSyncOptions) and bool(sync.save)

    def definition(self, loc: Location) -> list[Location]:
        result = self._request(
            lambda client: client.text_document_definition_async(
                self._definition_params(loc)
            ),
            None,
        )
        return _locations(result, self._path)

    def hover(self, loc: Location) -> str | None:
        hover = self._request(
            lambda client: client.text_document_hover_async(self._hover_params(loc)),
            None,
        )
        return _hover_text(hover) if hover is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        result = self._request(
            lambda client: client.text_document_completion_async(
                self._completion_params(loc)
            ),
            None,
        )
        return _completions(result, self._uri(loc.path), self._path)

    def definition_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        return self._request_async(
            lambda client: client.text_document_definition_async(
                self._definition_params(loc)
            ),
            lambda result: _locations(result, self._path),
            [],
            about=loc.path,
        )

    def hover_async(self, loc: Location) -> concurrent.futures.Future[str | None]:
        return self._request_async(
            lambda client: client.text_document_hover_async(self._hover_params(loc)),
            lambda hover: _hover_text(hover) if hover is not None else None,
            None,
            about=loc.path,
        )

    def completions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Completion]]:
        return self._request_async(
            lambda client: client.text_document_completion_async(
                self._completion_params(loc)
            ),
            lambda result: _completions(result, self._uri(loc.path), self._path),
            [],
        )

    def completion_edits_async(self, path: str, completion: Completion) -> concurrent.futures.Future[list[TextEdit]]:
        return self._request_async(
            lambda client: client.completion_item_resolve_async(completion.asked_later),
            lambda item: _text_edits(self._uri(path), item.additional_text_edits or (), self._path),
            [],
        )

    def completion_about_async(self, path: str, completion: Completion) -> concurrent.futures.Future[str]:
        item = completion.about_later

        async def request(client: _Client) -> types.CompletionItem | None:
            provider = self._capabilities.completion_provider if self._capabilities is not None else None
            # rust-analyzer answers for what has `data`, though it says it does not
            asked = provider is not None and (provider.resolve_provider or item.data is not None)
            return await client.completion_item_resolve_async(item) if asked else None

        return self._request_async(request, lambda found: _documentation(found or item, path), "")

    def signature_async(self, loc: Location) -> concurrent.futures.Future[Signature | None]:
        async def request(client: _Client) -> types.SignatureHelp | None:
            if not self._has("signature_help_provider"):
                return None
            document = types.TextDocumentIdentifier(uri=self._uri(loc.path))
            return await client.text_document_signature_help_async(types.SignatureHelpParams(document, _position(loc.range.start)))

        return self._request_async(request, _signature, None, about=loc.path)

    def uses_async(self, loc: Location) -> concurrent.futures.Future[list[Range]]:
        """Of the name at `loc`, in its file."""

        async def request(client: _Client) -> list[types.DocumentHighlight] | None:
            if not self._has("document_highlight_provider"):
                return None
            document = types.TextDocumentIdentifier(uri=self._uri(loc.path))
            return await client.text_document_document_highlight_async(types.DocumentHighlightParams(document, _position(loc.range.start)))

        return self._request_async(request, lambda found: [Range(_position(each.range.start), _position(each.range.end)) for each in found or ()], [], about=loc.path)

    def colours_async(self, path: str) -> concurrent.futures.Future[list[Coloured]]:
        async def request(client: _Client) -> list[Coloured]:
            provider = getattr(self._capabilities, "semantic_tokens_provider", None)
            if provider is None or not provider.full:
                return []
            document = types.TextDocumentIdentifier(uri=self._uri(path))
            found = await client.text_document_semantic_tokens_full_async(types.SemanticTokensParams(document))
            return _coloured(found.data, provider.legend.token_types) if found else []  # the server may have ended meanwhile

        return self._request_async(request, lambda found: found, [], about=path)

    def hints_async(self, path: str, lines: int) -> concurrent.futures.Future[list[Hint]]:
        async def request(client: _Client) -> list[types.InlayHint] | None:
            if not self._has("inlay_hint_provider"):
                return None
            document = types.TextDocumentIdentifier(uri=self._uri(path))
            whole = types.Range(types.Position(0, 0), types.Position(lines, 0))
            return await client.text_document_inlay_hint_async(types.InlayHintParams(document, whole))

        return self._request_async(request, lambda found: [_hint(each) for each in found or ()], [], about=path)

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        return self._request_async(
            self._if_offered("declaration_provider", lambda client: client.text_document_declaration_async(self._declaration_params(loc))),
            lambda result: _locations(result, self._path),
            [],
        )

    def kin_async(self, loc: Location, kin: Kin) -> concurrent.futures.Future[list[Location] | None]:
        async def request(client: _Client) -> list[Location] | None:
            if not self._has(f"{kin}_provider"):
                return None
            document, place = types.TextDocumentIdentifier(uri=self._uri(loc.path)), _position(loc.range.start)
            if kin == "implementation":
                found = await client.text_document_implementation_async(types.ImplementationParams(document, place))
            else:
                found = await client.text_document_type_definition_async(types.TypeDefinitionParams(document, place))
            return _locations(found, self._path)

        return self._request_async(request, lambda found: found, None)

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        return self._request_async(
            self._if_offered("references_provider", lambda client: client.text_document_references_async(self._reference_params(loc))),
            lambda result: _locations(result, self._path),
            [],
            about=loc.path,
        )

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[Change]]:
        return self._request_async(
            lambda client: client.text_document_rename_async(
                self._rename_params(loc, new_name)
            ),
            lambda result: _workspace_changes(result, self._path),
            [],
            errors=RenameError,
        )

    def file_moved_async(self, old: str, new: str) -> concurrent.futures.Future[list[TextEdit]]:
        moves = types.RenameFilesParams(files=[types.FileRename(old_uri=self._uri(old), new_uri=self._uri(new))])

        async def request(client: _Client) -> types.WorkspaceEdit | None:
            if not self._follows_renames():
                return None
            if self._language == "rust":
                return await self._asked_once_rust_reads(client, moves)
            while True:
                answer = await client.workspace_will_rename_files_async(moves)
                if time.monotonic() - self._started_at > _READING_SECONDS or self._read_the_project(answer):
                    return answer
                await asyncio.sleep(_READING_PAUSE)

        return self._request_async(request, lambda result: _text_only(_workspace_changes(result, self._path)), [])

    async def _asked_once_rust_reads(self, client: _Client, moves: types.RenameFilesParams) -> types.WorkspaceEdit | None:
        """rust-analyzer answers nothing of a rename until it has read the project, which takes as long as it takes: the
        caller gives up before `_MOST_READING_SECONDS`, and nobody can tell the server so."""
        end = time.monotonic() + _MOST_READING_SECONDS
        while not self._rust_ready() and time.monotonic() < end:
            answer = await client.workspace_will_rename_files_async(moves)
            if answer is not None or self._stopping:
                return answer
            await asyncio.sleep(_READING_PAUSE)
        return await client.workspace_will_rename_files_async(moves)

    def _read_the_project(self, answer: types.WorkspaceEdit | None) -> bool:
        """basedpyright names every file it looked in, those with nothing to change too: just started, it
        knows the open ones only."""
        if answer is None or answer.changes:
            return True
        named = {self._path(change.text_document.uri) for change in answer.document_changes or () if isinstance(change, types.TextDocumentEdit)}
        with self._documents_lock:
            return not named <= self._documents.keys()

    def _follows_renames(self) -> bool:
        workspace = self._capabilities and self._capabilities.workspace
        operations = workspace and workspace.file_operations
        return bool(operations and operations.will_rename)

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        return self._request_async(
            lambda client: client.text_document_document_symbol_async(
                types.DocumentSymbolParams(
                    text_document=types.TextDocumentIdentifier(uri=self._uri(path))
                )
            ),
            lambda result: _document_symbols(result, path, self._path),
            [],
            about=path,
        )

    def selection_ranges_async(self, path: str, places: list[Position]) -> concurrent.futures.Future[list[list[Range]]]:
        async def request(client: _Client) -> list[types.SelectionRange] | None:
            if self._capabilities is None or not self._capabilities.selection_range_provider:
                return None  # it would be an error
            at = [types.Position(line=place.line, character=place.character) for place in places]
            document = types.TextDocumentIdentifier(uri=self._uri(path))
            return await client.text_document_selection_range_async(types.SelectionRangeParams(text_document=document, positions=at))

        return self._request_async(request, lambda result: [_growing(item) for item in result or []], [], about=path)

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        return self._request_async(
            self._if_offered("workspace_symbol_provider", lambda client: client.workspace_symbol_async(types.WorkspaceSymbolParams(query=query))),
            lambda result: _workspace_symbols(result, self._path),
            [],
        )

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool, only: Range | None = None
    ) -> concurrent.futures.Future[list[TextEdit]]:
        async def request(client: _Client) -> list[types.TextEdit] | None:
            capabilities = self._capabilities
            # a server that cannot format would error, so no request is sent
            if capabilities is None:
                return None
            document = types.TextDocumentIdentifier(uri=self._uri(path))
            options = types.FormattingOptions(tab_size=tab_size, insert_spaces=insert_spaces)
            if only is not None:
                if not capabilities.document_range_formatting_provider:
                    return None
                return await client.text_document_range_formatting_async(
                    types.DocumentRangeFormattingParams(text_document=document, options=options, range=_lsp_range(only))
                )
            if not capabilities.document_formatting_provider:
                return None
            return await client.text_document_formatting_async(types.DocumentFormattingParams(text_document=document, options=options))

        uri = self._uri(path)
        return self._request_async(
            request,
            lambda result: (
                _text_edits(uri, result, self._path) if result is not None else []
            ),
            [],
        )

    def organize_imports_async(self, loc: Location) -> concurrent.futures.Future[list[Change]]:
        """What the server's own action for it changes, `loc` being the whole file."""
        return _then(self.code_actions_async(loc, _ORGANIZE_IMPORTS), self._changes_of_first)

    def _changes_of_first(self, actions: list[CodeAction]) -> concurrent.futures.Future[list[Change]]:
        action = next((action for action in actions if action.kind.startswith(_ORGANIZE_IMPORTS)), None)
        if action is not None and not action.edits and action.command is not None:
            return self.run_command_async(action.command)
        answer: concurrent.futures.Future = concurrent.futures.Future()
        _answer(answer, action.edits if action is not None else [])
        return answer

    def code_actions_async(
        self, loc: Location, only: str = ""
    ) -> concurrent.futures.Future[list[CodeAction]]:
        async def request(client: _Client) -> list[types.CodeAction] | None:
            capabilities = self._capabilities
            # a server without code actions would error, so no request is sent
            if capabilities is None or not capabilities.code_action_provider:
                return None
            provider = capabilities.code_action_provider
            resolve = isinstance(provider, types.CodeActionOptions) and bool(
                provider.resolve_provider
            )
            uri = self._uri(loc.path)
            diagnostics = [
                item
                for item in self._published.get(self._path(uri), [])
                if _touches(item.range, loc.range)
            ]
            answer = await client.text_document_code_action_async(
                types.CodeActionParams(
                    text_document=types.TextDocumentIdentifier(uri=uri),
                    range=_lsp_range(loc.range),
                    context=types.CodeActionContext(diagnostics=diagnostics, only=[only] if only else None),
                )
            )
            if answer is None:
                return None
            kept: list[types.CodeAction] = []
            for item in answer:
                if isinstance(item, types.Command):
                    item = types.CodeAction(title=item.title, command=item)
                if item.disabled is not None:
                    continue
                if item.edit is None and item.command is None and resolve:
                    item = await client.code_action_resolve_async(item)
                if self._can_do(item):
                    command = item.command if item.command and self._runs(item.command.command) else None
                    kept.append(attrs.evolve(item, command=command))
            return kept

        return self._request_async(
            request,
            lambda result: (
                _code_actions(result, self._path) if result is not None else []
            ),
            [],
        )

    def _can_do(self, item: types.CodeAction) -> bool:
        """Whether it does something here. An edit counts without its command: one that is neither the server's
        nor Candide's only shows something in another editor."""
        return item.edit is not None or (item.command is not None and self._runs(item.command.command))

    def _runs(self, command: str) -> bool:
        provider = self._capabilities and self._capabilities.execute_command_provider
        return command in RENAME_COMMANDS or (provider is not None and command in provider.commands)

    def run_command_async(self, command: ServerCommand) -> concurrent.futures.Future[list[Change]]:
        """The server is told its edits are applied as they arrive: they are this future's answer, for the
        caller to apply. One command at a time, so that each edit has its command."""

        async def request(client: _Client) -> list[types.WorkspaceEdit]:
            async with self._one_command:
                self._command_edits = edits = []
                try:
                    await client.workspace_execute_command_async(
                        types.ExecuteCommandParams(command=command.name, arguments=list(command.arguments))
                    )
                finally:
                    self._command_edits = None
                return edits

        return self._request_async(
            request,
            lambda edits: [each for edit in edits for each in _workspace_changes(edit, self._path)],
            [],
            errors=CommandError,
        )

    def _take_edit(self, params: types.ApplyWorkspaceEditParams) -> types.ApplyWorkspaceEditResult:
        """An edit no command of ours asked for is refused: nobody chose it."""
        if self._command_edits is None:
            return types.ApplyWorkspaceEditResult(applied=False, failure_reason="not asked for")
        self._command_edits.append(params.edit)
        return types.ApplyWorkspaceEditResult(applied=True)

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]:
        # send_request_async is a plain function needing a running loop, so it
        # must run inside a coroutine on the session's loop, not in this thread.
        async def request(client: _Client) -> str | None:
            return await client.protocol.send_request_async(
                "textDocument/switchSourceHeader",
                types.TextDocumentIdentifier(uri=self._uri(path)),
            )

        return self._request_async(
            request,
            lambda result: self._path(result) if result is not None else None,
            None,
        )

    def incoming_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]:
        return self._hierarchy_async(
            loc,
            "call_hierarchy_provider",
            lambda client, at: client.text_document_prepare_call_hierarchy_async(
                types.CallHierarchyPrepareParams(**at)
            ),
            lambda client, item: client.call_hierarchy_incoming_calls_async(
                types.CallHierarchyIncomingCallsParams(item=item)
            ),
            lambda call: Call(
                self._hierarchy_item(call.from_), _sites(call.from_ranges)
            ),
        )

    def outgoing_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]:
        return self._hierarchy_async(
            loc,
            "call_hierarchy_provider",
            lambda client, at: client.text_document_prepare_call_hierarchy_async(
                types.CallHierarchyPrepareParams(**at)
            ),
            lambda client, item: client.call_hierarchy_outgoing_calls_async(
                types.CallHierarchyOutgoingCallsParams(item=item)
            ),
            lambda call: Call(self._hierarchy_item(call.to), _sites(call.from_ranges)),
        )

    def supertypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]:
        if self._language == "python" and not self.tells_types:
            return self._bases_async(loc)
        return self._hierarchy_async(
            loc,
            "type_hierarchy_provider",
            lambda client, at: client.text_document_prepare_type_hierarchy_async(
                types.TypeHierarchyPrepareParams(**at)
            ),
            lambda client, item: client.type_hierarchy_supertypes_async(
                types.TypeHierarchySupertypesParams(item=item)
            ),
            self._hierarchy_item,
        )

    def _bases_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]:
        # basedpyright has no type hierarchy: read the class statement's bases instead
        async def request(client: _Client) -> list[HierarchyItem]:
            bases = class_bases(self._text_of(loc.path), loc.range.start.line)
            return [
                item
                for name, line, character in bases
                for item in await self._resolved_base(
                    client, loc.path, name, line, character
                )
            ]

        return self._hierarchy_request(request, lambda items: items)

    async def _resolved_base(
        self, client: _Client, path: str, name: str, line: int, character: int
    ) -> list[HierarchyItem]:
        answer = await client.text_document_definition_async(
            types.DefinitionParams(
                text_document=types.TextDocumentIdentifier(uri=self._uri(path)),
                position=types.Position(line=line, character=character),
            )
        )
        places = _locations(answer, self._path)
        if not places:
            raise Unavailable(f"the language server cannot resolve the base {name}")
        return [HierarchyItem(name, "class", place) for place in places]

    def _text_of(self, path: str) -> str:
        with self._documents_lock:
            remembered = self._documents.get(path)
        if remembered is not None:
            return remembered[1]
        try:
            return (self._root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise Unavailable(f"cannot read {path}: {error}") from error

    @property
    def tells_types(self) -> bool:
        """Whether the server has a type hierarchy."""
        return self._has("type_hierarchy_provider")

    def _if_offered(self, capability: str, ask: Callable[[_Client], Awaitable]) -> Callable[[_Client], Awaitable]:
        """`ask`, or no answer from a server that does not offer it: some end when they are asked all the same."""

        async def request(client: _Client):
            return await ask(client) if self._has(capability) else None

        return request

    def _has(self, capability: str) -> bool:
        return bool(getattr(self._capabilities, capability, None))

    def subtypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]:
        return self._hierarchy_async(
            loc,
            "type_hierarchy_provider",
            lambda client, at: client.text_document_prepare_type_hierarchy_async(
                types.TypeHierarchyPrepareParams(**at)
            ),
            lambda client, item: client.type_hierarchy_subtypes_async(
                types.TypeHierarchySubtypesParams(item=item)
            ),
            self._hierarchy_item,
        )

    def _hierarchy_async(self, loc, capability, prepare, relate, convert):
        async def request(client: _Client) -> list:
            if not self._has(capability):
                raise Unavailable("the language server does not support it")
            at = {
                "text_document": types.TextDocumentIdentifier(uri=self._uri(loc.path)),
                "position": _position(loc.range.start),
            }
            centres = await prepare(client, at) or []
            answers = [await relate(client, centre) or [] for centre in centres]
            return [found for answer in answers for found in answer]

        return self._hierarchy_request(
            request, lambda found: [convert(one) for one in found]
        )

    def _hierarchy_request(self, request, convert):
        async def timed(client: _Client):
            try:
                return await asyncio.wait_for(request(client), self._hierarchy_timeout)
            except asyncio.TimeoutError:
                raise Unavailable(
                    f"the language server did not answer in {self._hierarchy_timeout:g} s"
                ) from None

        return self._request_async(
            timed,
            _unreadable_as_unavailable(convert),
            Unavailable("the language server is not running"),
            errors=Unavailable,
        )

    def _hierarchy_item(self, item: types.CallHierarchyItem) -> HierarchyItem:
        span = item.selection_range
        return HierarchyItem(
            item.name,
            _symbol_kind(item.kind),
            self._path.location(item.uri, span),
            item.detail or "",
        )

    def _definition_params(self, loc: Location) -> types.DefinitionParams:
        return types.DefinitionParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )

    def _hover_params(self, loc: Location) -> types.HoverParams:
        return types.HoverParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )

    def _completion_params(self, loc: Location) -> types.CompletionParams:
        return types.CompletionParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
            context=types.CompletionContext(
                trigger_kind=types.CompletionTriggerKind.Invoked
            ),
        )

    def _declaration_params(self, loc: Location) -> types.DeclarationParams:
        return types.DeclarationParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )

    def _reference_params(self, loc: Location) -> types.ReferenceParams:
        return types.ReferenceParams(
            context=types.ReferenceContext(include_declaration=True),
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
        )

    def _rename_params(self, loc: Location, new_name: str) -> types.RenameParams:
        return types.RenameParams(
            text_document=types.TextDocumentIdentifier(uri=self._uri(loc.path)),
            position=_position(loc.range.start),
            new_name=new_name,
        )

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

    def _start_connect(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._begin_connect)
        except RuntimeError:
            pass

    def _begin_connect(self) -> None:
        if self._stopping or self._client is not None or self._connecting is not None:
            return
        self._decided.clear()
        self.refusal = ""
        self._generation += 1
        self._capabilities = None
        self._open_tokens.clear()
        self._primed = False
        self._started_at = time.monotonic()
        client = _Client(self, self._generation)
        self._connecting = client
        task = asyncio.ensure_future(self._connect(client))
        self._connect_future = task
        task.add_done_callback(self._forget_connect)

    def _forget_connect(self, task: asyncio.Task) -> None:
        if self._connect_future is task:
            self._connect_future = None

    async def _connect(self, client: _Client) -> None:
        def diagnostics(params):
            self._diagnostics(params)

        def configuration(params):
            return self._configuration(params)

        client.feature("textDocument/publishDiagnostics")(diagnostics)
        client.feature("workspace/configuration")(configuration)
        client.feature("workspace/applyEdit")(lambda params: self._take_edit(params))
        for asked in _ACCEPTED:
            client.feature(asked)(lambda params: None)
        client.feature("$/progress")(lambda params: self._on_progress(params))
        client.feature("window/logMessage")(
            lambda params: _LOGGER.info("%s server: %s", self._language, params.message)
        )
        try:
            await client.start_io(*self._command, env={**os.environ, **self._environment} if self._environment else None, **OWN_GROUP)
            own_group(client._server)
            if self._stopping:
                await self._discard(client)
                return
            result = await client.initialize_async(self._initialize_params())
            self._capabilities = result.capabilities
            for method in self._cannot & _OFFERED_BY.keys():
                setattr(self._capabilities, _OFFERED_BY[method], None)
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
        self._connected.set()
        self._decided.set()

    def _remember(self, path: str, language: str, text: str, version: int) -> None:
        with self._documents_lock:
            self._documents[path] = (language, text, version)

    def _remember_text(self, path: str, text: str, version: int) -> None:
        with self._documents_lock:
            language, _, _ = self._documents.get(path, ("", "", 0))
            self._documents[path] = (language, text, version)

    def _send_every_open(self, client: _Client) -> None:
        with self._documents_lock:
            documents, configured = list(self._documents.items()), dict(self._configured)
        if configured:
            client.workspace_did_change_configuration(types.DidChangeConfigurationParams(settings=configured))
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
        root_uri = from_fs_path(str(self._root))
        return types.InitializeParams(
            process_id=os.getpid(),
            root_uri=root_uri,
            root_path=str(self._root),
            capabilities=types.ClientCapabilities(
                workspace=types.WorkspaceClientCapabilities(
                    configuration=True,
                    apply_edit=True,
                    workspace_edit=types.WorkspaceEditClientCapabilities(
                        document_changes=True, resource_operations=list(types.ResourceOperationKind)
                    ),
                    execute_command=types.ExecuteCommandClientCapabilities(dynamic_registration=False),
                    workspace_folders=True,
                    file_operations=types.FileOperationClientCapabilities(will_rename=True),
                    did_change_watched_files=types.DidChangeWatchedFilesClientCapabilities(
                        dynamic_registration=False  # every change is sent, asked for or not
                    ),
                ),
                window=types.WindowClientCapabilities(work_done_progress=True),
                text_document=types.TextDocumentClientCapabilities(
                    synchronization=types.TextDocumentSyncClientCapabilities(
                        dynamic_registration=False, did_save=True
                    ),
                    publish_diagnostics=types.PublishDiagnosticsClientCapabilities(related_information=True),
                    definition=types.DefinitionClientCapabilities(link_support=True),
                    hover=types.HoverClientCapabilities(
                        content_format=[
                            types.MarkupKind.Markdown,
                            types.MarkupKind.PlainText,
                        ]
                    ),
                    completion=types.CompletionClientCapabilities(
                        completion_item=types.ClientCompletionItemOptions(
                            snippet_support=True,
                            # rust-analyzer offers what is not imported only to one that can ask for it
                            resolve_support=types.ClientCompletionItemResolveOptions(["additionalTextEdits", "documentation", "detail"]),
                            documentation_format=[types.MarkupKind.Markdown, types.MarkupKind.PlainText],
                        )
                    ),
                    signature_help=types.SignatureHelpClientCapabilities(
                        signature_information=types.ClientSignatureInformationOptions(
                            documentation_format=[types.MarkupKind.PlainText],
                            parameter_information=types.ClientSignatureParameterInformationOptions(label_offset_support=True),
                            active_parameter_support=True,
                        )
                    ),
                    document_highlight=types.DocumentHighlightClientCapabilities(),
                    semantic_tokens=types.SemanticTokensClientCapabilities(
                        # not `full=True`, which says the same: arduino-language-server never answers a client that writes it so
                        requests=types.ClientSemanticTokensRequestOptions(full=types.ClientSemanticTokensRequestFullDelta(delta=False)),
                        token_types=[kind.value for kind in types.SemanticTokenTypes],
                        token_modifiers=[],
                        formats=[types.TokenFormat.Relative],
                        augments_syntax_tokens=True,
                    ),
                    inlay_hint=types.InlayHintClientCapabilities(),
                    # without it servers answer a flat list whose ranges start at `def`, not
                    # at the name, and carry no extent
                    document_symbol=types.DocumentSymbolClientCapabilities(
                        hierarchical_document_symbol_support=True
                    ),
                    selection_range=types.SelectionRangeClientCapabilities(),
                    call_hierarchy=types.CallHierarchyClientCapabilities(
                        dynamic_registration=False
                    ),
                    type_hierarchy=types.TypeHierarchyClientCapabilities(
                        dynamic_registration=False
                    ),
                    # without it servers (clangd) answer commands only, with neither kind nor preference
                    code_action=types.CodeActionClientCapabilities(
                        code_action_literal_support=types.ClientCodeActionLiteralOptions(
                            code_action_kind=types.ClientCodeActionKindOptions(
                                value_set=list(types.CodeActionKind)
                            )
                        ),
                        is_preferred_support=True,
                        disabled_support=True,
                        data_support=True,
                        resolve_support=types.ClientCodeActionResolveOptions(
                            properties=["edit"]
                        ),
                    ),
                ),
            ),
            initialization_options=dict(self._settings),
            workspace_folders=[
                types.WorkspaceFolder(uri=root_uri, name=self._root.name)
            ],
        )

    def _on_progress(self, params: types.ProgressParams) -> None:
        """A server names the work it reports: rust-analyzer tells several at once, of which all must have ended."""
        token = str(params.token)
        if not token.startswith(_INDEX_PROGRESS):
            return
        value = params.value
        kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
        if kind in ("begin", "report"):
            self._open_tokens.add(token)
        elif kind == "end":
            self._open_tokens.discard(token)
            if _CACHE_PRIMING in token:
                self._primed = True

    def _rust_ready(self) -> bool:
        """rust-analyzer has read the project: it says nothing of a rename before that."""
        return self._primed and not self._open_tokens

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
        # the raw objects: their data field matters to code action servers
        if self._path.cell(params.uri) is not None:
            return  # of a closed notebook: those of an open one are of its code as one file
        path = self._path(params.uri)  # not the address: a server may write it its own way
        self._published[path] = list(params.diagnostics)
        items = [
            Diagnostic(_range(item), _severity(item.severity), item.message, str(item.code or ""), self._notes(item))
            for item in params.diagnostics
        ]
        try:
            self._on_diagnostics(path, params.version, items)
        except Exception:
            _LOGGER.exception("diagnostics callback failed")

    def _notes(self, item: types.Diagnostic) -> tuple[str, ...]:
        return tuple(
            f"{self._path(each.location.uri)}:{each.location.range.start.line + 1}:{each.location.range.start.character + 1}: note: {each.message}"
            for each in item.related_information or ()
        )

    def _server_exited(self, server: asyncio.subprocess.Process) -> None:
        crashed = self._client is not None and not self._stopping
        self._client = None
        self._capabilities = None
        self._open_tokens.clear()
        self._primed = False
        self._connected.clear()
        self._decided.clear()
        self._resolve_pending()
        if crashed and self._on_crash is not None:
            self._status_reported = True
            self._on_crash(self, server.returncode)
        elif not self._stopping:
            self._report_unavailable(f"server exited with code {server.returncode}")

    def _report_unavailable(self, reason: object) -> None:
        if self._status_reported or self._stopping:
            return
        self._status_reported = True
        message = f"{self._language} language server unavailable: {reason}"
        self.refusal = message
        self._decided.set()
        try:
            self._on_status(message)
        except Exception:
            _LOGGER.exception("language server status callback failed")

    async def _discard(self, client: _Client) -> None:
        # pygls keeps its subprocess private and offers no accessor.
        server = client._server
        if server is not None and server.returncode is None:
            await _kill(server)
        else:
            try:
                await asyncio.wait_for(client.stop(), 2)
            except Exception:
                pass

    async def _shutdown(self) -> None:
        connecting = self._connecting
        task = self._connect_future
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, 3)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
            except Exception:
                pass
        self._resolve_pending()
        self._connecting = None
        if connecting is not None:
            await self._discard(connecting)
        client, self._client = self._client, None
        self._capabilities = None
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
                await _kill(server)

    async def _answer_of(self, make: Callable[[_Client], Awaitable], client: _Client, asked_of: dict[str, int], about: str = ""):
        """A server drops a question when its copy of a file changes meanwhile, also by what it was told of how the file is
        compiled: asked again while the text is the one it was asked of. Who changes it asks anew."""
        for wait in _ASKED_AGAIN_AFTER:
            try:
                return await make(client)
            except JsonRpcException as error:
                if error.code != _CONTENT_MODIFIED or self._versions(about) != asked_of:
                    raise
            await asyncio.sleep(wait)
        return await make(client)

    def _versions(self, about: str = "") -> dict[str, int]:
        """Of the file asked of, or of all."""
        with self._documents_lock:
            return {path: version for path, (_language, _text, version) in self._documents.items() if about in ("", path)}

    def _request(self, make: Callable[[_Client], Awaitable], default):
        client = self._client
        loop = self._loop
        if client is None or loop is None:
            return default
        future = asyncio.run_coroutine_threadsafe(self._answer_of(make, client, self._versions()), loop)
        try:
            return future.result(_REQUEST_TIMEOUT)
        except concurrent.futures.TimeoutError:
            future.cancel()
            _LOGGER.warning("language server request timed out")
        except Exception:
            self._log_failure("language server request failed")
        return default

    def _log_failure(self, what: str, error: BaseException | bool = True) -> None:
        """Not what a server being stopped leaves without an answer."""
        if not self._stopping:
            _LOGGER.error(what, exc_info=error)

    def _request_async(self, make, convert, default, errors=False, about: str = ""):
        """`about`: the file asked of, to tell when the server could not read it at all."""
        future: concurrent.futures.Future = concurrent.futures.Future()
        client = self._client
        loop = self._loop
        if self._stopping or client is None or loop is None or loop.is_closed():
            _answer(future, default)
            return future
        with self._pending_lock:
            self._pending.append((future, default))
        request = self._answer_of(make, client, self._versions(about), about)

        def start() -> None:  # run_coroutine_threadsafe would send it a turn later: after a change that was made after it
            asyncio.eager_task_factory(loop, request).add_done_callback(finished)

        def finished(done: asyncio.Future) -> None:
            if done.cancelled():
                self._settle(future, default)
                return
            error = done.exception()
            if error is not None:
                if about and _UNREAD in str(error):
                    self._on_unread(about)
                elif not isinstance(error, Unavailable):  # an answer ("not supported"), not a fault
                    self._log_failure("language server request failed", error)
                if errors:
                    self._settle(future, None, errors(str(error)))
                else:
                    self._settle(future, default)
                return
            try:
                value = convert(done.result())
            except RenameError as error:
                self._settle(future, None if errors else default, error if errors else None)
                return
            except Exception:
                _LOGGER.exception("language server result conversion failed")
                value = default
            self._settle(future, value)

        try:
            loop.call_soon_threadsafe(start)
        except RuntimeError:
            request.close()
            self._settle(future, default)
        return future

    def _settle(
        self,
        future: concurrent.futures.Future,
        value,
        error: Exception | None = None,
    ) -> None:
        if not future.done():
            _answer(future, error if error is not None else value)
        with self._pending_lock:
            self._pending = [item for item in self._pending if item[0] is not future]

    def _resolve_pending(self) -> None:
        with self._pending_lock:
            pending, self._pending = self._pending, []
        for future, default in pending:
            if not future.done():
                _answer(future, default)

    def _notify(self, action: Callable[[_Client], None]) -> None:
        client = self._client
        if client is not None:
            self._deliver(client, action)

    def _deliver(self, client: _Client, action: Callable[[_Client], None]) -> None:
        if threading.current_thread() is self._thread:
            self._apply(client, action)
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._apply, client, action)
        except RuntimeError:
            pass

    def _apply(self, client: _Client, action: Callable[[_Client], None]) -> None:
        try:
            action(client)
        except Exception:
            _LOGGER.exception("language server notification failed")

    def _uri(self, path: str) -> str:
        candidate = pathlib.Path(path)
        if not candidate.is_absolute():
            candidate = self._root / candidate
        return from_fs_path(str(candidate))


def _unreadable_as_unavailable(convert):
    """A converter that returns Unavailable, which fails the future, where convert raises."""

    def converted(result):
        try:
            return convert(result)
        except Unavailable as error:
            return error
        except Exception as error:
            _LOGGER.exception("language server result conversion failed")
            return Unavailable(f"unreadable language server answer: {error}")

    return converted


def _answer(future: concurrent.futures.Future, value) -> None:
    """Settle a future with a value, or fail it when the value is an exception."""
    if isinstance(value, Exception):
        future.set_exception(value)
    else:
        future.set_result(value)


def _then(first: concurrent.futures.Future, call: Callable[[object], concurrent.futures.Future]) -> concurrent.futures.Future:
    """`call(answer of first)`'s own answer; a failure of either is the failure."""
    last: concurrent.futures.Future = concurrent.futures.Future()

    def finished(done: concurrent.futures.Future) -> None:
        error = done.exception()
        _answer(last, error if error is not None else done.result())

    def go_on(done: concurrent.futures.Future) -> None:
        if done.exception() is not None:
            finished(done)
        else:
            call(done.result()).add_done_callback(finished)

    first.add_done_callback(go_on)
    return last


def _sites(ranges) -> tuple[Range, ...]:
    return tuple(Range(_position(span.start), _position(span.end)) for span in ranges)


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


def _locations(result, to_path: _Places) -> list[Location]:
    if result is None:
        return []
    items = result if isinstance(result, (list, tuple)) else [result]
    locations = []
    for item in items:
        if isinstance(item, types.LocationLink):
            uri, span = item.target_uri, item.target_selection_range
        else:
            uri, span = item.uri, item.range
        locations.append(to_path.location(uri, span))
    return locations


def _symbol_kind(kind) -> str:
    try:
        return types.SymbolKind(kind).name.lower()
    except ValueError:
        return "symbol"


def _document_symbol(item, container: str, path: str) -> Symbol:
    return Symbol(
        name=item.name,
        kind=_symbol_kind(item.kind),
        location=Location(
            path,
            Range(
                _position(item.selection_range.start),
                _position(item.selection_range.end),
            ),
        ),
        container=container,
        extent=Range(_position(item.range.start), _position(item.range.end)),
    )


def _flatten_symbols(item, container: str, path: str, symbols: list[Symbol]) -> None:
    symbols.append(_document_symbol(item, container, path))
    for child in item.children or []:
        _flatten_symbols(child, item.name, path, symbols)


def _document_symbols(result, path: str, to_path: _Places) -> list[Symbol]:
    if result is None:
        return []
    # the server answers either a DocumentSymbol tree or a flat SymbolInformation list
    if (
        isinstance(result, list)
        and result
        and isinstance(result[0], types.DocumentSymbol)
    ):
        symbols: list[Symbol] = []
        for item in result:
            _flatten_symbols(item, "", path, symbols)
        return symbols
    return [_workspace_symbol(item, to_path) for item in result]


def _workspace_symbol(item, to_path: _Places) -> Symbol:
    span = getattr(item.location, "range", None)
    if span is None:
        # a WorkspaceSymbol's location may name only the file (LocationUriOnly)
        span = types.Range(
            start=types.Position(line=0, character=0),
            end=types.Position(line=0, character=0),
        )
    return Symbol(
        name=item.name,
        kind=_symbol_kind(item.kind),
        location=to_path.location(item.location.uri, span),
        container=item.container_name or "",
    )


def _workspace_symbols(result, to_path: _Places) -> list[Symbol]:
    if result is None:
        return []
    return [_workspace_symbol(item, to_path) for item in result]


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


def _signature(help: types.SignatureHelp | None) -> Signature | None:
    if help is None or not help.signatures:
        return None
    index = help.active_signature if (help.active_signature or 0) < len(help.signatures) else 0
    shown = help.signatures[index or 0]
    active = shown.active_parameter if shown.active_parameter is not None else help.active_parameter
    several = f"{(index or 0) + 1} of {len(help.signatures)}" if len(help.signatures) > 1 else ""
    note = "\n".join(filter(None, (several, _first_words(shown.documentation))))
    return Signature(shown.label, _parameter(shown, active), note)


def _parameter(shown: types.SignatureInformation, active: int | None) -> tuple[int, int]:
    """Its characters in the signature's label; (0, 0) for none, as after the last one."""
    parameters = shown.parameters or ()
    if active is None or not 0 <= active < len(parameters):
        return 0, 0
    label = parameters[active].label
    if not isinstance(label, str):
        begin, end = (len(shown.label.encode("utf-16-le")[: 2 * unit].decode("utf-16-le", "ignore")) for unit in label)
        return begin, end
    begin = shown.label.find(label, shown.label.find("(") + 1)
    return (begin, begin + len(label)) if begin >= 0 else (0, 0)


def _first_words(documentation: str | types.MarkupContent | None) -> str:
    """The first paragraph, as plain text: a card above the line being typed stays small."""
    said = documentation if isinstance(documentation, str) else getattr(documentation, "value", "")
    words = " ".join(said.strip().split("\n\n")[0].split())
    return words if len(words) <= _MOST_NOTE else f"{words[:_MOST_NOTE].rsplit(' ', 1)[0]}\u2026"


def _completion(item: types.CompletionItem, edits: tuple[TextEdit, ...], path: str) -> Completion:
    label = item.label.lstrip("\u2022 ") or item.label  # clangd puts a dot before what needs an #include, a space before the others
    insert = getattr(item.text_edit, "new_text", None) or item.insert_text or label
    snippet = item.insert_text_format == types.InsertTextFormat.Snippet
    asked_later = item if item.data is not None and not edits else None  # rust-analyzer answers, though it says it does not
    replaces = _range(item.text_edit) if isinstance(item.text_edit, types.TextEdit) else None
    about = _documentation(item, path) if item.documentation else ""
    return Completion(label, insert, _beside(item, edits), snippet, replaces, edits, asked_later, about, None if about else item)


def _documentation(item: types.CompletionItem, path: str) -> str:
    """In Markdown. The detail comes first when it is a signature: some servers put it in the documentation too."""
    said = item.documentation
    words = said if isinstance(said, str) else said.value if said is not None else ""
    if words.strip() and getattr(said, "kind", types.MarkupKind.PlainText) == types.MarkupKind.PlainText:
        words = _fenced(words.strip(), "text")
    detail = item.detail or ""
    signature = _fenced(detail, "python" if is_notebook(path) else pathlib.PurePath(path).suffix[1:])
    return "\n\n".join(filter(None, (signature if len(detail) >= _SIGNATURE and detail not in words else "", words.strip())))


def _fenced(text: str, language: str) -> str:
    return f"```{language}\n{text.replace('```', "'''")}\n```"


def _beside(item: types.CompletionItem, edits: tuple[TextEdit, ...]) -> str:
    """Python's says "Auto-import" of each, and the module beside it."""
    module = item.label_details.description if item.label_details else None
    said = " ".join(dict.fromkeys(filter(None, (item.detail, module))))
    return said or next((line.strip() for edit in edits for line in edit.new_text.splitlines() if line.strip()), "")


def _coloured(data: list[int], kinds: list[str]) -> list[Coloured]:
    """Five numbers a name, each place counted from the name before."""
    found, line, begin = [], 0, 0
    for lines, characters, length, kind, _modifiers in zip(*[iter(data)] * 5):
        line, begin = line + lines, characters + (0 if lines else begin)
        if 0 <= kind < len(kinds):
            found.append(Coloured(line, (begin, begin + length), kinds[kind]))
    return found


def _hint(item: types.InlayHint) -> Hint:
    said = item.label if isinstance(item.label, str) else "".join(part.value for part in item.label)
    before, after = " " if item.padding_left else "", " " if item.padding_right else ""
    return Hint(_position(item.position), f"{before}{' '.join(said.split())}{after}")


def _completions(result, uri: str, to_path: _Places) -> list[Completion]:
    if result is None:
        return []
    items = sorted(result.items if isinstance(result, types.CompletionList) else result, key=lambda item: item.sort_text or item.label)
    return [_completion(item, tuple(_text_edits(uri, item.additional_text_edits or (), to_path)), to_path(uri)) for item in items]


def _text_edits(uri: str, items, to_path: _Places) -> list[TextEdit]:
    return [to_path.edit(uri, item) for item in items]


def _growing(item: types.SelectionRange | None) -> list[Range]:
    ranges = []
    while item is not None and len(ranges) < _MOST_NESTED:
        ranges.append(_range(item))
        item = item.parent
    return ranges


def _lsp_range(span: Range) -> types.Range:
    return types.Range(
        start=types.Position(line=span.start.line, character=span.start.character),
        end=types.Position(line=span.end.line, character=span.end.character),
    )


def _touches(span: types.Range, where: Range) -> bool:
    # a diagnostic counts when it shares a line with the requested range
    return span.start.line <= where.end.line and span.end.line >= where.start.line


def _code_action(item: types.CodeAction, to_path: _Places) -> CodeAction:
    return CodeAction(
        title=item.title,
        kind=item.kind or "",
        preferred=item.is_preferred or False,
        edits=_workspace_changes(item.edit, to_path),
        command=ServerCommand(item.command.command, tuple(item.command.arguments or ())) if item.command else None,
    )


def _code_actions(result, to_path: _Places) -> list[CodeAction]:
    actions = [_code_action(item, to_path) for item in result]
    # stable: the preferred ones first, then the server's order
    actions.sort(key=lambda action: not action.preferred)
    return actions


def _workspace_changes(result: types.WorkspaceEdit | None, to_path: _Places) -> list[Change]:
    if result is None:
        return []
    if result.document_changes is None:
        return [edit for uri, items in (result.changes or {}).items() for edit in _text_edits(uri, items, to_path)]
    return [change for item in result.document_changes for change in _document_change(item, to_path)]


def _document_change(item, to_path: _Places) -> list[Change]:
    if isinstance(item, types.TextDocumentEdit):
        return _text_edits(item.text_document.uri, item.edits, to_path)
    options = item.options
    if isinstance(item, types.RenameFile):
        return [FileChange("rename", to_path(item.old_uri), to_path(item.new_uri))]
    if isinstance(item, types.CreateFile):
        return [FileChange("create", to_path(item.uri), lenient=bool(options and options.ignore_if_exists))]
    return [FileChange("delete", to_path(item.uri), lenient=bool(options and options.ignore_if_not_exists))]


def _text_only(changes: list[Change]) -> list[TextEdit]:
    return [change for change in changes if isinstance(change, TextEdit)]
