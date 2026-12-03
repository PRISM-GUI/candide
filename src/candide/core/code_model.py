import concurrent.futures
import threading
from dataclasses import dataclass
from typing import Protocol

from candide.core.documents import Documents
from candide.core.location import Location, Range


@dataclass(frozen=True)
class Completion:
    label: str
    insert: str = ""
    detail: str = ""


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # lower-case LSP SymbolKind name: "class", "function", "method", "variable", ...
    location: (
        Location  # where to jump: the name itself (DocumentSymbol.selection_range)
    )
    container: str = ""  # the enclosing symbol's name, "" at top level


@dataclass(frozen=True)
class TextEdit:
    path: str
    range: Range  # LSP positions: line and UTF-16 character, like Location
    new_text: str


@dataclass(frozen=True)
class CodeAction:
    title: str
    kind: str  # LSP CodeActionKind, "" when the server gives none
    preferred: bool
    edits: list[TextEdit]


class RenameError(Exception):
    """A language server refused a rename; its message says why."""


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

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]: ...

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]: ...

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[TextEdit]]: ...

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]: ...

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]: ...

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool
    ) -> concurrent.futures.Future[list[TextEdit]]: ...

    def code_actions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[CodeAction]]: ...

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]: ...


class CodeModel:
    def __init__(self, documents: Documents):
        self._documents = documents
        self._providers: dict[str, CodeProvider] = {}

    def add_provider(self, language: str, provider: CodeProvider) -> None:
        if language in self._providers:
            raise ValueError(f"language {language!r} already has a provider")
        self._providers[language] = provider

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

    def declaration_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.declaration_async(loc)

    def references_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.references_async(loc)

    def rename_async(
        self, loc: Location, new_name: str
    ) -> concurrent.futures.Future[list[TextEdit]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.rename_async(loc, new_name)

    def document_symbols_async(
        self, path: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered([])
        return provider.document_symbols_async(path)

    def workspace_symbols_async(
        self, query: str
    ) -> concurrent.futures.Future[list[Symbol]]:
        providers = list(self._providers.values())
        if not providers:
            return _answered([])
        futures = [provider.workspace_symbols_async(query) for provider in providers]
        return _combined(futures)

    def formatting_async(
        self, path: str, tab_size: int, insert_spaces: bool
    ) -> concurrent.futures.Future[list[TextEdit]]:
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered([])
        return provider.formatting_async(path, tab_size, insert_spaces)

    def code_actions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[CodeAction]]:
        provider = self._provider(loc)
        if provider is None:
            return _answered([])
        return provider.code_actions_async(loc)

    def switch_source_header_async(
        self, path: str
    ) -> concurrent.futures.Future[str | None]:
        provider = self._provider_for_path(path)
        if provider is None:
            return _answered(None)
        return provider.switch_source_header_async(path)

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
