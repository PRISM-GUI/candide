from dataclasses import dataclass
from typing import Protocol

from candide.core.documents import Documents
from candide.core.location import Location


@dataclass(frozen=True)
class Completion:
    label: str
    insert: str = ""
    detail: str = ""


class CodeProvider(Protocol):
    def definition(self, loc: Location) -> list[Location]: ...

    def hover(self, loc: Location) -> str | None: ...

    def completions(self, loc: Location) -> list[Completion]: ...


class CodeModel:
    def __init__(self, documents: Documents):
        self._documents = documents
        self._providers: dict[str, CodeProvider] = {}

    def add_provider(self, language: str, provider: CodeProvider) -> None:
        self._providers[language] = provider

    def definition(self, loc: Location) -> list[Location]:
        provider = self._provider(loc)
        return provider.definition(loc) if provider is not None else []

    def hover(self, loc: Location) -> str | None:
        provider = self._provider(loc)
        return provider.hover(loc) if provider is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        provider = self._provider(loc)
        return provider.completions(loc) if provider is not None else []

    def _provider(self, loc: Location) -> CodeProvider | None:
        document = self._documents.get(loc.path)
        if document is None:
            return None
        return self._providers.get(document.language)
