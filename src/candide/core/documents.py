import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.languages import Languages


@dataclass(frozen=True)
class Document:
    path: str
    language: str
    text: str
    version: int


class Documents:
    def __init__(self, languages: Languages):
        self._languages = languages
        self._documents: dict[str, Document] = {}
        self._observers: list[Callable[[str, Document | None], None]] = []

    def open(self, path: str) -> Document:
        language = self._languages.for_path(path)
        document = Document(
            path,
            language.name if language is not None else "",
            pathlib.Path(path).read_text(encoding="utf-8"),
            0,
        )
        self._documents[path] = document
        self._notify("open", document)
        return document

    def change(self, path: str, text: str) -> Document:
        current = self._documents[path]
        document = Document(path, current.language, text, current.version + 1)
        self._documents[path] = document
        self._notify("change", document)
        return document

    def close(self, path: str) -> None:
        if self._documents.pop(path, None) is not None:
            self._notify("close", None)

    def get(self, path: str) -> Document | None:
        return self._documents.get(path)

    def observe(
        self, callback: Callable[[str, Document | None], None]
    ) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _notify(self, event: str, document: Document | None) -> None:
        for callback in list(self._observers):
            callback(event, document)
