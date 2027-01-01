import concurrent.futures
import threading
from dataclasses import dataclass, field
from typing import Literal, Protocol

from candide.core.documents import Documents
from candide.core.location import Location, Position, Range


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # lower-case LSP SymbolKind name: "class", "function", "method", "variable", ...
    location: (
        Location  # where to jump: the name itself (DocumentSymbol.selection_range)
    )
    container: str = ""  # the enclosing symbol's name, "" at top level
    extent: Range | None = None  # the whole definition (DocumentSymbol.range); None when unknown


@dataclass(frozen=True)
class Signature:
    """What the call around a place takes."""

    text: str
    lit: tuple[int, int] = (0, 0)  # the argument that place is in: characters of `text`
    note: str = ""


@dataclass(frozen=True)
class TextEdit:
    path: str
    range: Range  # LSP positions: line and UTF-16 character, like Location
    new_text: str


@dataclass(frozen=True)
class Completion:
    label: str
    insert: str = ""
    detail: str = ""
    snippet: bool = False  # `insert` has places to fill in: "for ${1:x} in ${2:xs}:$0"
    replaces: Range | None = None  # the text around the caret, `"a-k"` with its quotes; None: the word typed
    edits: tuple[TextEdit, ...] = ()  # what the name needs elsewhere: its import, for the text it was offered in
    asked_later: object = field(default=None, compare=False, repr=False)  # of the provider, which knows the edits once asked
    about: str = ""  # its signature and its documentation, in Markdown
    about_later: object = field(default=None, compare=False, repr=False)  # of the provider, which knows `about` once asked


@dataclass(frozen=True)
class FileChange:
    """A file to create, rename or delete, among a server's edits and in their order: those after a rename
    name the file as it is then."""

    what: str  # "create", "rename" or "delete"
    path: str
    new_path: str = ""  # of a rename
    lenient: bool = False  # nothing to do when the file is there already, or already gone


Change = TextEdit | FileChange


# What a server asks its editor to do after an action's edits, and Candide does.
RENAME_COMMANDS = frozenset({"editor.action.rename", "rust-analyzer.rename"})


@dataclass(frozen=True)
class ServerCommand:
    """Something its language server does when asked, and answers with edits; one of RENAME_COMMANDS is the
    window's to do."""

    name: str
    arguments: tuple = ()


Kin = Literal["implementation", "type_definition"]


@dataclass(frozen=True)
class CodeAction:
    title: str
    kind: str  # LSP CodeActionKind, "" when the server gives none
    preferred: bool
    edits: list[Change]
    command: ServerCommand | None = None  # run after the edits: it may answer with more of them


@dataclass(frozen=True)
class HierarchyItem:
    name: str
    kind: str  # lower-case LSP SymbolKind name, like Symbol.kind
    location: Location  # the name itself (selection range), like Symbol.location
    detail: str = ""


@dataclass(frozen=True)
class Call:
    item: HierarchyItem
    # call sites: in the caller's file for incoming calls, in the centre's for outgoing
    sites: tuple[Range, ...]


@dataclass(frozen=True)
class Coloured:
    """A name, and what the language server knows it to be. `characters` are UTF-16 units of the line."""

    line: int
    characters: tuple[int, int]
    kind: str  # an LSP semantic token type: "class", "function", "macro", ...


@dataclass(frozen=True)
class Hint:
    """What the code leaves out: the type of a variable, the name of an argument."""

    at: Position
    text: str


class Unavailable(Exception):
    """A language server does not answer a request; the message says why."""


class RenameError(Exception):
    """A language server refused a rename; its message says why."""


class CommandError(Exception):
    """A language server could not do what a code action asked of it; its message says why."""


class CodeProvider(Protocol):
    def definition(self, loc: Location) -> list[Location]: ...

    def hover(self, loc: Location) -> str | None: ...

    def completions(self, loc: Location) -> list[Completion]: ...

    def definition_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]: ...

    def hover_async(self, loc: Location) -> concurrent.futures.Future[str | None]: ...

    def completions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Completion]]: ...

    def completion_edits_async(self, path: str, completion: Completion) -> concurrent.futures.Future[list[TextEdit]]: ...

    def completion_about_async(self, path: str, completion: Completion) -> concurrent.futures.Future[str]: ...

    def signature_async(self, loc: Location) -> concurrent.futures.Future[Signature | None]: ...

    def uses_async(self, loc: Location) -> concurrent.futures.Future[list[Range]]: ...

    def colours_async(self, path: str) -> concurrent.futures.Future[list[Coloured]]: ...

    def hints_async(self, path: str, lines: int) -> concurrent.futures.Future[list[Hint]]: ...

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]: ...

    def kin_async(self, loc: Location, kin: Kin) -> concurrent.futures.Future[list[Location] | None]: ...

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]: ...

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[Change]]: ...

    def file_moved_async(
        self, old: str, new: str
    ) -> concurrent.futures.Future[list[TextEdit]]: ...

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]: ...

    def selection_ranges_async(self, path: str, places: list[Position]) -> concurrent.futures.Future[list[list[Range]]]: ...

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]: ...

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool, lines: tuple[int, int] | None = None
    ) -> concurrent.futures.Future[list[TextEdit]]: ...

    def organize_imports_async(self, path: str) -> concurrent.futures.Future[list[Change]]: ...

    def code_actions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[CodeAction]]: ...

    def run_command_async(
        self, path: str, command: ServerCommand
    ) -> concurrent.futures.Future[list[Change]]: ...

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]: ...

    def incoming_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]: ...

    def outgoing_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]: ...

    def supertypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]: ...

    def subtypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]: ...


class CodeModel:
    def __init__(self, documents: Documents):
        self._documents = documents
        self._providers: dict[str, CodeProvider] = {}

    def add_provider(self, language: str, provider: CodeProvider) -> None:
        if language in self._providers:
            raise ValueError(f"language {language!r} already has a provider")
        self._providers[language] = provider

    def providers(self) -> list[CodeProvider]:
        return list(self._providers.values())

    def provider_of(self, language: str) -> CodeProvider | None:
        return self._providers.get(language)

    def definition(self, loc: Location) -> list[Location]:
        provider = self._provider(loc)
        return provider.definition(loc) if provider is not None else []

    def hover(self, loc: Location) -> str | None:
        provider = self._provider(loc)
        return provider.hover(loc) if provider is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        provider = self._provider(loc)
        return provider.completions(loc) if provider is not None else []

    def definition_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.definition_async(loc)

    def hover_async(self, loc: Location) -> concurrent.futures.Future[str | None]:
        provider = self._provider(loc)
        if provider is None:
            return _answered(None)
        return provider.hover_async(loc)

    def completions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Completion]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.completions_async(loc)

    def completion_edits_async(self, path: str, completion: Completion) -> concurrent.futures.Future[list[TextEdit]]:
        """The edits of one that has `asked_later`."""
        provider = self._provider(Location(path, Range(Position(0, 0), Position(0, 0))))
        return provider.completion_edits_async(path, completion) if provider is not None else _answered([])

    def completion_about_async(self, path: str, completion: Completion) -> concurrent.futures.Future[str]:
        """The `about` of one that has `about_later`."""
        provider = self._provider(Location(path, Range(Position(0, 0), Position(0, 0))))
        return provider.completion_about_async(path, completion) if provider is not None else _answered("")

    def signature_async(self, loc: Location) -> concurrent.futures.Future[Signature | None]:
        provider = self._provider(loc)
        return provider.signature_async(loc) if provider is not None else _answered(None)

    def uses_async(self, loc: Location) -> concurrent.futures.Future[list[Range]]:
        """Of the name at `loc`, in its file."""
        provider = self._provider(loc)
        return provider.uses_async(loc) if provider is not None else _answered([])

    def colours_async(self, path: str) -> concurrent.futures.Future[list[Coloured]]:
        """Of a whole file; [] when the server does not say."""
        provider = self._provider_for_path(path)
        return provider.colours_async(path) if provider is not None else _answered([])

    def hints_async(self, path: str, lines: int) -> concurrent.futures.Future[list[Hint]]:
        """Of the file's first `lines` lines."""
        provider = self._provider_for_path(path)
        return provider.hints_async(path, lines) if provider is not None else _answered([])

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.declaration_async(loc)

    def kin_async(self, loc: Location, kin: Kin) -> concurrent.futures.Future[list[Location] | None]:
        """What carries out the name at `loc`, or the type of what it holds; None when the server cannot say."""
        provider = self._provider(loc)
        return provider.kin_async(loc, kin) if provider is not None else _answered(None)

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.references_async(loc)

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[Change]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.rename_async(loc, new_name)

    def file_moved_async(
        self, language: str, old: str, new: str
    ) -> concurrent.futures.Future[list[TextEdit]]:
        """What the project's files of `language` need when the file or folder `old` becomes `new`:
        asked before it does, so the edits name the files as they were."""
        provider = self._providers.get(language)
        if provider is None:
            return _answered([])
        return provider.file_moved_async(old, new)

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered([])
        return provider.document_symbols_async(path)

    def selection_ranges_async(self, path: str, places: list[Position]) -> concurrent.futures.Future[list[list[Range]]]:
        """For each place, what is round it, the smallest first; [] when the server does not say."""
        provider = self._provider_for_path(path)
        return provider.selection_ranges_async(path, places) if provider is not None else _answered([])

    @property
    def settling(self) -> bool:
        """A language server starts, or still reads the project: an answer about all of it may miss things."""
        return any(getattr(provider, "settling", False) for provider in self.providers())

    def wake(self, seconds: float) -> bool:
        """Starts the servers that do not run and waits until they answer; False when there was none to start. Not on the
        window's thread."""
        asleep = [provider for provider in self.providers() if getattr(provider, "asleep", False)]
        for provider in asleep:
            provider.wake()
        return any([provider.wait_ready(seconds) for provider in asleep])

    def refusals(self) -> list[str]:
        """Why some servers that were asked for do not run."""
        return [why for provider in self.providers() if (why := getattr(provider, "refusal", ""))]

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        """Of the whole project. It starts the servers that do not run yet, whose first answers are then empty: see `settling`."""
        providers = self.providers()
        if not providers:
            return _answered([])
        futures = [provider.workspace_symbols_async(query) for provider in providers]
        return _combined(futures)

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool, lines: tuple[int, int] | None = None
    ) -> concurrent.futures.Future[list[TextEdit]]:
        """`lines`: only those from the first to the last, counted from 1."""
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered([])
        return provider.formatting_async(path, tab_size, insert_spaces, lines)

    def organize_imports_async(self, path: str) -> concurrent.futures.Future[list[Change]]:
        """[] when they are in order, or when nothing can tell."""
        provider = self._provider_for_path(path)
        return provider.organize_imports_async(path) if provider is not None else _answered([])

    def code_actions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[CodeAction]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.code_actions_async(loc)

    def run_command_async(
        self, path: str, command: ServerCommand
    ) -> concurrent.futures.Future[list[Change]]:
        """The edits the server of `path` answers with: for the caller to apply. A CommandError says why not."""
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered([])
        return provider.run_command_async(path, command)

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]:
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered(None)
        return provider.switch_source_header_async(path)

    def incoming_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]:
        provider = self._provider(loc)
        if provider is None:
            return _unavailable(loc.path)
        return provider.incoming_calls_async(loc)

    def outgoing_calls_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Call]]:
        provider = self._provider(loc)
        if provider is None:
            return _unavailable(loc.path)
        return provider.outgoing_calls_async(loc)

    def supertypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]:
        provider = self._provider(loc)
        if provider is None:
            return _unavailable(loc.path)
        return provider.supertypes_async(loc)

    def subtypes_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[HierarchyItem]]:
        provider = self._provider(loc)
        if provider is None:
            return _unavailable(loc.path)
        return provider.subtypes_async(loc)

    def _provider(self, loc: Location) -> CodeProvider | None:
        return self._provider_for_path(loc.path)

    def _provider_for_path(self, path: str) -> CodeProvider | None:
        document = self._documents.get(path)
        if document is None:
            return None
        return self._providers.get(document.language)


def _answered(value):
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(value)
    return future


def _unavailable(path: str):
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_exception(Unavailable(f"no language server for {path}"))
    return future


def _combined(futures: list[concurrent.futures.Future]) -> concurrent.futures.Future:
    """A future giving all the futures' results, in order, once every one is done.

    A future that fails or is cancelled contributes [].
    """
    combined: concurrent.futures.Future = concurrent.futures.Future()
    answers = [None] * len(futures)
    remaining = len(futures)
    # the callbacks settle from the providers' own threads, so the counter is shared
    lock = threading.Lock()

    def finished(index: int, done: concurrent.futures.Future) -> None:
        nonlocal remaining
        try:
            value = done.result()
        except Exception:
            value = []
        with lock:
            answers[index] = value
            remaining -= 1
            if remaining == 0 and not combined.done():
                combined.set_result([item for group in answers for item in group])

    for index, future in enumerate(futures):
        future.add_done_callback(lambda done, index=index: finished(index, done))
    return combined
