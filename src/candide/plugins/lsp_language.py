"""A language served by a language server: diagnostics to facts, and the code model's
definition, hover and completion. Each language plugin describes itself with a Spec."""

from __future__ import annotations

import concurrent.futures
import os
import pathlib
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from candide.core import fpga_tools, npm, released, server_choice, setup, tools
from candide.core.code_model import (
    Call,
    Change,
    CodeAction,
    Coloured,
    Completion,
    HierarchyItem,
    Hint,
    Kin,
    ServerCommand,
    Signature,
    Symbol,
    TextEdit,
    Unavailable,
)
from candide.core.core import Core
from candide.core.documents import Document
from candide.core.download import DownloadError
from candide.core.facts import Fact
from candide.core.files import as_document
from candide.core.languages import Formatter, Language, Server
from candide.core.location import Location, Position, Range, byte_to_utf16
from candide.core.script_cells import without_shown_values
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder

if TYPE_CHECKING:  # what it imports takes 0.3 s: when a server starts, not when the window opens
    from candide.lsp.session import Diagnostic, LspSession

IDLE_SECONDS = 600.0  # a server nobody asks, in a project without a window, is stopped after that
_MOST_CRASHES, _CRASHES_SECONDS = 3, 300.0


def _no_settings(core: Core, folder: BuildFolder | None, server: Server) -> dict:
    return dict(server.settings)


def _no_arguments(folder: BuildFolder | None) -> list[str]:
    return []


def _all_of_it(path: str, facts: list[Fact]) -> list[Fact]:
    return facts


class CannotStart(Exception):
    """The language's server lacks something to start with; the message says what, for the status bar."""


@dataclass(frozen=True)
class Spec:
    language: str
    settings: Callable[[Core, BuildFolder | None, Server], dict] = _no_settings
    arguments: Callable[[BuildFolder | None], list[str]] = _no_arguments
    environment: Callable[[], dict[str, str]] = dict  # what the server finds there besides Candide's own
    sift: Callable[[str, list[Fact]], list[Fact]] = _all_of_it  # what is shown of the server's messages on a file
    follows_build: bool = True  # started again when another build folder is chosen

    @property
    def source(self) -> str:
        return f"lsp:{self.language}"


def choose_server(core: Core, language: str, name: str) -> None:
    """Saves the server for `language` and restarts it on the UI thread. A server that is not
    installed is refused, and the running session is left alone."""
    bundle = _bundle(core, language)
    server = server_choice.named(bundle, name)
    if not server_choice.installed(server):
        raise ValueError(f"{name} is not installed")
    if server_choice.chosen(bundle).name == name:
        core.post(partial(core.set_status, f"{bundle.display_name}: {name} is already in use"))
        return
    _use(core, bundle, name)


def install_server(
    core: Core, language: str, name: str = "", run: tools.Run = subprocess.run
) -> str:
    """Install Language Server: installs the server `name` (the chosen one when none is named)
    into Candide's tools environment, then uses it."""
    bundle = _bundle(core, language)
    server = server_choice.named(bundle, name or server_choice.chosen(bundle).name)
    _install(core, server, run)
    _use(core, bundle, server.name)
    return f"{language}: {server.name}"


def choose_formatter(core: Core, language: str, name: str, run: tools.Run = subprocess.run) -> str:
    """Saves what formats `language`, installed first into Candide's tools environment when it is missing."""
    bundle = _bundle(core, language)
    chosen = server_choice.named_formatter(bundle, name)
    if not server_choice.installed(chosen):
        _install(core, chosen, run)
    core.settings.set_entry("formatters", bundle.name, name)
    return f"{bundle.display_name} files are formatted by {name}"


def _install(core: Core, program: Server | Formatter, run: tools.Run) -> None:
    if not program.installable:
        raise ValueError(f"Candide cannot install {program.name}" + (f": {program.get}" if program.get else ""))
    core.post(partial(core.set_status, f"Installing {program.name}\u2026"))
    try:
        if program.npm:
            npm.install(program.npm, run)
        elif program.install:
            tools.install(program.install, run)
        else:
            released.install(program.command[0], program.release, lambda said: core.post(partial(core.set_status, f"{program.name}: {said}")))
    except (tools.InstallError, DownloadError) as error:
        raise tools.InstallError(f"Could not install {program.name}: {error}") from error


def update_servers(core: Core, run: tools.Run = subprocess.run) -> str:
    """Update Language Servers: upgrades the servers and formatters installed in Candide's tools environment and
    restarts the running ones that changed."""
    requirements, packages = _installed_requirements(core), _installed_packages(core)
    changed = tools.upgrade(requirements, run) if requirements else []
    changed += npm.upgrade(packages, run) if packages else []
    changed += [each.name for each in _downloaded(core) if released.install(each.command[0], each.release)]
    _restart_changed(core, changed)
    return ", ".join(changed) or "up to date"


def _bundle(core: Core, language: str) -> Language:
    bundle = core.languages.get(language)
    if bundle is None:
        raise ValueError(f"no language {language!r}")
    return bundle


def _use(core: Core, bundle: Language, name: str) -> None:
    core.settings.set_entry("servers", bundle.name, name)
    provider = core.code_model.provider_of(bundle.name)
    core.post(partial(_switch, core, provider, bundle.display_name, name))


def _programs(core: Core) -> list[Server | Formatter]:
    return [program for language in core.languages.all() for program in [*language.servers, *language.formatters]]


def _installed_requirements(core: Core) -> list[str]:
    installed = [each.install for each in _programs(core) if each.install and tools.executable(each.command[0]).exists()]
    return list(dict.fromkeys(installed))


def _installed_packages(core: Core) -> list[str]:
    installed = [package for each in _programs(core) if each.npm and npm.program(each.command[0], each.npm) for package in each.npm]
    return list(dict.fromkeys(installed))


def _downloaded(core: Core) -> list[Server | Formatter]:
    return [each for each in _programs(core) if each.release and released.program(each.command[0], each.release)]


def _restart_changed(core: Core, changed: list[str]) -> None:
    for language in core.languages.all():
        if not language.servers or not _comes_from(server_choice.chosen(language), changed):
            continue
        provider = core.code_model.provider_of(language.name)
        if isinstance(provider, LspLanguage):
            core.post(provider.restart)


def _comes_from(server: Server, changed: list[str]) -> bool:
    return not {server.name, server.install, *server.npm}.isdisjoint(changed)


def _switch(core: Core, provider, display: str, name: str) -> None:
    core.set_status(f"{display}: {name}")
    if isinstance(provider, LspLanguage):
        provider.restart()


def format_edits(path: str, text: str, output: str) -> list[TextEdit]:
    """The formatter's output as one whole-document edit, or none if it changed nothing."""
    if output == text:
        return []
    last_line = text.rpartition("\n")[2]
    # end of the text, LSP units: number of newlines, UTF-16 length of the last line
    end = Position(
        text.count("\n"),
        byte_to_utf16(last_line, len(last_line.encode("utf-8"))),
    )
    return [TextEdit(path, Range(Position(0, 0), end), output)]


def _answered(value):
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(value)
    return future


class LspLanguage:
    def __init__(self, core: Core, spec: Spec):
        self._core = core
        self._spec = spec
        self._running: LspSession | None = None  # `_session` is the one to ask
        self._using = threading.RLock()  # around `_running` and what follows
        self._used = 0.0  # when it was last asked
        self.resting = False  # it was stopped because nobody asked it: the next question starts it
        self._idle: threading.Timer | None = None
        self._starting = self._stopped = False
        self._told_then: tuple[list[str], dict] | None = None
        self._build_then: object = None
        self._crashes: list[float] = []  # when it ended by itself, lately
        self._why_not = ""  # said once: why there is no server
        self._refused = ""  # the same, for an agent
        self._open: dict[str, Document] = {}
        self._heard: set[str] = set()  # the files it has read since they were opened
        self._said: dict[str, list[Fact]] = {}  # by file, what the server says of it
        self._saying = threading.Condition()  # around `_said` and what is shown of it
        self._waking = threading.Lock()
        self._woken = False
        self._wake: concurrent.futures.Future | None = None  # the last one done for a search
        self._kept_open = ""  # the file `wake` opened
        self._format_pool = concurrent.futures.ThreadPoolExecutor(1)
        core.facts.clear(spec.source)
        self._unsubscribe_documents = core.documents.observe(self._document_event)
        self._unsubscribe_build = core.workspace.observe_build(self._build_changed)
        self._seen: set[str] = set()  # files the server was told of
        self._unsubscribe_files = core.workspace.observe(self._files_changed)
        core.code_model.add_provider(spec.language, self)

    def stop(self) -> None:
        self._unsubscribe_documents()
        self._unsubscribe_build()
        self._unsubscribe_files()
        with self._using:
            session, self._running, self.resting, self._stopped = self._running, None, False, True
            idle, self._idle = self._idle, None
        if idle is not None:
            idle.cancel()
            idle.join()  # it may be stopping the server
        if session is not None:
            session.stop()
        if self._kept_open:
            self._core.documents.release(self._kept_open)
        self._format_pool.shutdown()

    @property
    def _session(self) -> LspSession | None:
        """The server to ask or to tell of an edit, started again when it was stopped for want of questions."""
        with self._using:
            self._used = time.monotonic()
            return self._ensure_session() if self.resting else self._running

    @property
    def asleep(self) -> bool:
        """No server runs: none was needed yet, or it was stopped because nobody asked it."""
        return self._running is None

    @property
    def settling(self) -> bool:
        session, wake = self._running, self._wake
        return (wake is not None and not wake.done()) or (session is not None and session.settling)

    def wake(self, path: str | None = None) -> None:
        """For a question about the whole project, asked before any of its files was opened: starts the server with one of
        them, `path` or the first, because clangd reads the project only once it has a file. Tried once. Not on the
        window's thread: the project's files may still have to be listed."""
        with self._waking:
            if self._never_needed() and (path := path or self._first_file()) is not None:
                self._kept_open = path
                try:
                    self._core.documents.open(path, lease=True)
                except (OSError, ValueError):
                    self._kept_open = ""
                    self._ensure_session()
                if self._came_alone(path):
                    self._core.documents.release(path)  # so that it counts as opened when the user does it
                    self._kept_open = ""
            self._woken = True

    def _came_alone(self, path: str) -> bool:
        """No server came with the file: there is none, or the folder is not trusted."""
        return self._kept_open == path and self._running is None and self._core.settled.is_set()

    def _never_needed(self) -> bool:
        return not self._woken and not self._open and self._running is None

    def _first_file(self) -> str | None:
        of = self._core.languages.for_path
        return next((path for path in self._core.workspace.files() if (it := of(path)) is not None and it.name == self._spec.language), None)

    def _watch_idle(self, seconds: float) -> None:
        if self._idle is not None:
            self._idle.cancel()
        self._idle = threading.Timer(seconds, self._rest_if_idle)
        self._idle.daemon = True
        self._idle.start()

    def _rest_if_idle(self) -> None:
        """An agent's worktree and a project in the background have no window."""
        with self._using:
            session = self._running
            if session is None or self._idle is not threading.current_thread():
                return
            in_use = self._core.window is not None or session.indexing
            left = IDLE_SECONDS if in_use else self._used + IDLE_SECONDS - time.monotonic()
            if left > 0:
                self._watch_idle(left)
                return
            self._running, self.resting = None, True
        session.stop()

    def wait_ready(self, timeout: float) -> bool:
        """The server is connected, waiting up to `timeout` s for it; False without a session."""
        session = self._session
        return session is not None and session.wait_connected(timeout)

    @property
    def refusal(self) -> str:
        """Why the server that was asked for does not run; "" when it does, or was not asked for."""
        session = self._running
        return session.refusal if session is not None else self._refused

    @property
    def indexing(self) -> bool:
        session = self._running
        return session is not None and session.indexing

    def definition(self, loc: Location) -> list[Location]:
        session = self._session
        return session.definition(loc) if session is not None else []

    def hover(self, loc: Location) -> str | None:
        session = self._session
        return session.hover(loc) if session is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        session = self._session
        return session.completions(loc) if session is not None else []

    def definition_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.definition_async(loc)

    def hover_async(self, loc: Location) -> concurrent.futures.Future[str | None]:
        session = self._session
        if session is None:
            return _answered(None)
        return session.hover_async(loc)

    def completions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Completion]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.completions_async(loc)

    def completion_edits_async(self, path: str, completion: Completion) -> concurrent.futures.Future[list[TextEdit]]:
        session = self._session
        return session.completion_edits_async(path, completion) if session is not None else _answered([])

    def completion_about_async(self, path: str, completion: Completion) -> concurrent.futures.Future[str]:
        session = self._session
        return session.completion_about_async(path, completion) if session is not None else _answered("")

    def signature_async(self, loc: Location) -> concurrent.futures.Future[Signature | None]:
        session = self._session
        return session.signature_async(loc) if session is not None else _answered(None)

    def colours_async(self, path: str) -> concurrent.futures.Future[list[Coloured]]:
        session = self._session
        return session.colours_async(path) if session is not None else _answered([])

    def hints_async(self, path: str, lines: int) -> concurrent.futures.Future[list[Hint]]:
        session = self._session
        return session.hints_async(path, lines) if session is not None else _answered([])

    def uses_async(self, loc: Location) -> concurrent.futures.Future[list[Range]]:
        session = self._session
        return session.uses_async(loc) if session is not None else _answered([])

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.declaration_async(loc)

    def kin_async(self, loc: Location, kin: Kin) -> concurrent.futures.Future[list[Location] | None]:
        session = self._session
        return session.kin_async(loc, kin) if session is not None else _answered(None)

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.references_async(loc)

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[Change]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.rename_async(loc, new_name)

    def file_moved_async(self, old: str, new: str) -> concurrent.futures.Future[list[TextEdit]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.file_moved_async(old, new)

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.document_symbols_async(path)

    def selection_ranges_async(self, path: str, places: list[Position]) -> concurrent.futures.Future[list[list[Range]]]:
        session = self._session
        return session.selection_ranges_async(path, places) if session is not None else _answered([])

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        if self._never_needed():
            if self._wake is None or self._wake.done():
                self._wake = self._format_pool.submit(self.wake)
            return _answered([])
        session = self._session
        if session is None:
            return _answered([])
        return session.workspace_symbols_async(query)

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool, lines: tuple[int, int] | None = None
    ) -> concurrent.futures.Future[list[TextEdit]]:
        formatter = self._formatter()
        if formatter.command:
            command = server_choice.command if lines is None else lambda formatter: server_choice.lines_command(formatter, *lines)
            return self._format_pool.submit(self._format_with, formatter, command, path)
        session = None if formatter is server_choice.NO_FORMATTER else self._session
        if session is None:
            return _answered([])
        return session.formatting_async(path, tab_size, insert_spaces, self._whole_lines(path, lines))

    def _whole_lines(self, path: str, lines: tuple[int, int] | None) -> Range | None:
        document = self._core.documents.get(path)
        if lines is None or document is None:
            return None
        first, last = lines
        end = document.text.split("\n")[last - 1]
        return Range(Position(first - 1, 0), Position(last - 1, byte_to_utf16(end, len(end.encode()))))

    def organize_imports_async(self, path: str) -> concurrent.futures.Future[list[Change]]:
        formatter = self._formatter()
        if formatter.imports:
            return self._format_pool.submit(self._format_with, formatter, server_choice.imports_command, path)
        document = self._core.documents.get(path)
        session = self._session
        if session is None or document is None:
            return _answered([])
        whole = Range(Position(0, 0), Position(document.text.count("\n"), 0))
        return session.organize_imports_async(Location(path, whole))

    def code_actions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[CodeAction]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.code_actions_async(loc)

    def run_command_async(
        self, path: str, command: ServerCommand
    ) -> concurrent.futures.Future[list[Change]]:
        session = self._session
        if session is None:
            return _answered([])
        return session.run_command_async(command)

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]:
        session = self._session
        if session is None:
            return _answered(None)
        return session.switch_source_header_async(path)

    def incoming_calls_async(self, loc: Location) -> concurrent.futures.Future[list[Call]]:
        return self._hierarchy("incoming_calls_async", loc)

    def outgoing_calls_async(self, loc: Location) -> concurrent.futures.Future[list[Call]]:
        return self._hierarchy("outgoing_calls_async", loc)

    def supertypes_async(self, loc: Location) -> concurrent.futures.Future[list[HierarchyItem]]:
        return self._hierarchy("supertypes_async", loc)

    def subtypes_async(self, loc: Location) -> concurrent.futures.Future[list[HierarchyItem]]:
        return self._hierarchy("subtypes_async", loc)

    def _hierarchy(self, request: str, loc: Location) -> concurrent.futures.Future:
        """No server is an answer the graph must not read as "none"."""
        session = self._session
        if session is None:
            failed = concurrent.futures.Future()
            failed.set_exception(Unavailable("no language server"))
            return failed
        return getattr(session, request)(loc)

    def _formatter(self) -> Formatter:
        bundle = self._core.languages.get(self._spec.language)
        return server_choice.formatter(bundle) if bundle is not None else server_choice.NO_FORMATTER

    def _format_with(self, formatter: Formatter, command: Callable[[Formatter], list[str]], path: str) -> list[TextEdit]:
        if not server_choice.installed(formatter):
            raise RuntimeError(f"{formatter.name} is not installed")
        if not self._may_run(formatter):
            raise RuntimeError(f"{formatter.name} runs what the project brings: trust the folder first")
        relative = self._relative(path)
        document = self._core.documents.get(path)
        if document is not None:
            text = document.text
        else:
            text = (self._core.workspace.root / relative).read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="candide-format-", ignore_cleanup_errors=True) as folder:
            copy = pathlib.Path(folder) / pathlib.PurePath(relative).name
            argv = command(formatter)
            if "{text}" in argv:
                copy.write_text(text, encoding="utf-8", newline="")
            process = subprocess.run(
                [item.replace("{path}", relative).replace("{text}", str(copy)) for item in argv],
                input=text.encode("utf-8"),
                check=False,
                capture_output=True,
                cwd=self._core.workspace.root,
                timeout=30,
                env={**os.environ, **fpga_tools.environment()},
            )
        if process.returncode != 0:
            stderr = process.stderr.decode("utf-8", errors="replace").strip()
            message = stderr.splitlines()[0].replace(str(copy), relative) if stderr else f"{formatter.name} failed"
            raise RuntimeError(message)
        return format_edits(path, text, as_document(process.stdout.decode("utf-8")))

    def _relative(self, path: str) -> str:
        candidate = pathlib.Path(path)
        if candidate.is_absolute():
            candidate = candidate.resolve().relative_to(self._core.workspace.root)
        return candidate.as_posix()

    def _document_event(self, event: str, document: Document | None) -> None:
        if document is None or document.language != self._spec.language:
            return
        if event == "open":
            with self._saying:
                self._heard.discard(document.path)
            self._open[document.path] = document
            if not self._core.settled.is_set():
                self._start_once_settled()
                return
            before = self._running
            if (session := self._ensure_session()) is not None and session is before:  # a new one has the open files
                session.open(document.path, self._id_of(document), document.text, document.version)
        elif event == "change":
            self._open[document.path] = document
            if (session := self._session) is not None:
                session.change(document.path, document.text, document.version)
        elif event == "close":
            self._open.pop(document.path, None)
            if (session := self._running) is not None:
                session.close(document.path)

    def _start_once_settled(self) -> None:
        """For the files a window opens with: it does not wait for their servers to start."""
        if not self._starting:
            self._starting = True
            threading.Thread(target=self._start_settled, name=f"candide-start-{self._spec.language}", daemon=True).start()

    def _start_settled(self) -> None:
        self._core.settled.wait()
        import candide.lsp.session  # noqa: F401 - not while `_using` is held: the window may ask for it

        self.start_missing()

    def start_missing(self) -> None:
        """Its server may be there now."""
        if self._running is None and not self.resting and self._open:
            self._ensure_session()

    def restart(self) -> None:
        """Stops the running session, if any, and starts the chosen server for the open documents."""
        with self._using:
            old, self._running = self._running, None
            self._woken = False
            self.resting = self.resting or old is not None
        if old is not None:
            old.stop()
        self._why_not = ""
        self._forget_said()
        if self._open:
            self._ensure_session()

    def _forget_said(self) -> None:
        with self._saying:
            self._said.clear()
            self._heard.clear()
            self._core.facts.clear(self._spec.source)

    def _crashed(self, session: LspSession, code: int | None) -> None:
        """On the session's thread. Started again, but not for ever: it may stop on what the project has."""
        now = time.monotonic()
        with self._using:
            if self._running is not session:
                return
            self._crashes = [at for at in self._crashes if now - at < _CRASHES_SECONDS] + [now]
            again = len(self._crashes) < _MOST_CRASHES
            self._running = None  # at once: a file opened now needs another one. After the last: a file saved or opened tries once more
        if again:
            self._forget_said()
        said = "was started again" if again else "stops each time: it is tried again when you save a file"
        bundle = self._core.languages.get(self._spec.language)
        name = bundle.display_name if bundle is not None else self._spec.language
        self._core.set_status(f"The {name} language server stopped (code {code}) and {said}")
        threading.Thread(target=self._replace, args=(session, again), name=f"candide-crashed-{self._spec.language}", daemon=True).start()

    def _replace(self, dead: LspSession, again: bool) -> None:
        dead.stop()
        if again:
            self.start_missing()

    def _server(self) -> Server | None:
        bundle = self._core.languages.get(self._spec.language)
        return server_choice.chosen(bundle) if bundle is not None and bundle.servers else None

    def _command(self, server: Server) -> list[str] | None:
        if not server_choice.installed(server):
            how = setup.how(setup.server_fix(self._spec.language, server))
            self._say_why_not(f"{server.name} not found \u2014 run Install Language Server", f"{server.name} is not installed: {how}")
            return None
        if not self._may_run(server):
            self._say_why_not(f"{server.name} runs what the project brings: it starts once you trust the folder")
            return None
        try:
            return [*server_choice.command(server), *self._spec.arguments(self._core.workspace.active_build)]
        except CannotStart as why:
            self._say_why_not(str(why))
            return None

    def _settings_of(self, server: Server) -> dict:
        settings = self._spec.settings(self._core, self._core.workspace.active_build, server)
        for section, said in self._core.server_settings.get(self._spec.language, dict)().items():
            settings = {**settings, section: {**settings.get(section, {}), **said} if isinstance(said, dict) else said}
        return settings if Trust().trusts(self._core.workspace.root) else settings | server.untrusted

    def _may_run(self, program: Server | Formatter) -> bool:
        return not program.trusted_only or Trust().trusts(self._core.workspace.root)

    def _say_why_not(self, reason: str, to_agents: str = "") -> None:
        self._refused = to_agents or reason
        if self._open.keys() == {self._kept_open}:
            return  # asked for by a search over the whole project: the user looks at no such file
        bundle = self._core.languages.get(self._spec.language)
        if self._why_not != reason and not (bundle is not None and bundle.aside):
            self._why_not = reason
            self._core.set_status(reason)

    def _id_of(self, document: Document) -> str:
        bundle = self._core.languages.get(self._spec.language)
        return bundle.id_of(document.path) if bundle is not None else document.language

    def _ensure_session(self) -> LspSession | None:
        """The session; when there is none, a new one with the open documents."""
        with self._using:
            self._used = time.monotonic()
            if self._running is None and not self._stopped and (session := self._start_session()) is not None:
                for document in list(self._open.values()):
                    session.open(document.path, self._id_of(document), document.text, document.version)
                self._running, self.resting, self._refused = session, False, ""
            return self._running

    def _start_session(self) -> LspSession | None:
        from candide.lsp.session import LspSession

        told = self._told_now()
        if told is None:
            return None
        self._told_then, self._build_then = told, self._read_of_build()
        command, settings = told
        session = LspSession(
            command,
            self._core.workspace.root,
            settings,
            self._publish_diagnostics,
            self._core.set_status,
            language=self._spec.language,
            cannot=self._server().cannot,
            environment=self._spec.environment(),
            on_crash=self._crashed,
            on_unread=self._could_not_read,
        )
        session.start()
        self._watch_idle(IDLE_SECONDS)
        return session

    def _files_changed(self, paths: set[str]) -> None:
        """A file is told as created the first time: the watcher does not say if it is new, and a
        server ignores a change to a file it does not know."""
        session = self._running
        if session is None:
            if paths & self._open.keys():  # saved: what was missing may have been installed in a terminal
                self.start_missing()
            return
        there = {path for path in paths if (self._core.workspace.root / path).exists()}
        kinds = {path: "Deleted" for path in paths - there}
        kinds |= {
            path: "Changed" if path in self._seen else "Created"
            for path in there
        }
        self._seen = (self._seen | there) - (paths - there)
        session.files_changed(kinds)
        for path in there & self._open.keys():
            session.saved(path)

    def _build_changed(self, folder) -> None:
        if not self._spec.follows_build:
            return
        if self._running is None or (self._told_now(), self._read_of_build()) != (self._told_then, self._build_then):
            self.restart()  # else it was only built again: the server keeps what it knows

    def _read_of_build(self) -> object:
        """What the server reads by itself in the build folder, to tell whether it changed."""
        return None

    def _told_now(self) -> tuple[list[str], dict] | None:
        """What a server that starts now is given."""
        server = self._server()
        command = self._command(server) if server is not None else None
        return None if command is None else (command, self._settings_of(server))

    def _publish_diagnostics(
        self, path: str, version: int | None, items: list[Diagnostic]
    ) -> None:
        kind = "diagnostic" if self._core.documents.is_file(path) else "cell_diagnostic"
        facts = [
            Fact(
                kind=kind,
                location=Location(path, item.range),
                source=self._spec.source,
                version=version,
                message=item.message,
                data={"severity": item.severity, "code": item.code, **({"notes": list(item.notes)} if item.notes else {})},
            )
            for item in items
        ]
        if path.endswith(".py") and (document := self._core.documents.get(path)) is not None:
            facts = without_shown_values(facts, document.text)
        with self._saying:
            self._said[path] = facts
            self._show(path)
            self._heard.add(path)
            self._saying.notify_all()

    def _could_not_read(self, path: str) -> None:
        """The server answers nothing about this file."""

    def said_of(self, path: str, seconds: float) -> list[Fact] | None:
        """What the server says of an open file, once it has read it; None when it did not in that time."""
        with self._saying:
            heard = self._saying.wait_for(lambda: path in self._heard, seconds)
            return self._spec.sift(path, self._said.get(path, [])) if heard else None

    def say_again(self, paths: Iterable[str]) -> None:
        """What `sift` keeps of these files has changed."""
        with self._saying:
            for path in self._said.keys() & set(paths):
                self._show(path)

    def _show(self, path: str) -> None:
        self._core.facts.replace(self._spec.source, path, self._spec.sift(path, self._said[path]))
