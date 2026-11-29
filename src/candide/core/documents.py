import logging
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.languages import Languages
from candide.core.workspace import Workspace

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Document:
    path: str
    language: str
    text: str
    version: int


class Documents:
    def __init__(self, languages: Languages, workspace: Workspace):
        self._languages = languages
        self._workspace = workspace
        self._documents: dict[str, Document] = {}
        self._observers: list[Callable[[str, Document | None], None]] = []

    def open(self, path: str) -> Document:
        key = self._key(path)
        language = self._languages.for_path(key)
        document = Document(
            key,
            language.name if language is not None else "",
            (self._workspace.root / key).read_text(encoding="utf-8"),
            0,
        )
        self._documents[key] = document
        self._notify("open", document)
        return document

    def change(self, path: str, text: str) -> Document:
        key = self._key(path)
        current = self._documents[key]
        document = Document(key, current.language, text, current.version + 1)
        self._documents[key] = document
        self._notify("change", document)
        return document

    def close(self, path: str) -> None:
        document = self._documents.pop(self._key(path), None)
        if document is not None:
            self._notify("close", document)

    def get(self, path: str) -> Document | None:
        return self._documents.get(self._key(path))

    def observe(
        self, callback: Callable[[str, Document | None], None]
    ) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _key(self, path: str) -> str:
        candidate = pathlib.Path(path)
        if candidate.is_absolute():
            candidate = candidate.relative_to(self._workspace.root)
        return candidate.as_posix()

    def _notify(self, event: str, document: Document | None) -> None:
        for callback in list(self._observers):
            try:
                callback(event, document)
            except Exception:
                _LOGGER.exception("document observer failed")
