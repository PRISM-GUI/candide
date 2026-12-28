import logging
import pathlib
import threading
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.languages import Languages
from candide.core.workspace import Workspace

_LOGGER = logging.getLogger(__name__)


class NotTextError(ValueError):
    """Raised by `Documents.open` for a file that is not UTF-8 text."""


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
        self._no_files: set[str] = set()  # opened by open_text
        self._wanted: set[str] = set()  # opened by a user (not leased), which release leaves alone
        self._lock = threading.Lock()
        self._observers: list[Callable[[str, Document | None], None]] = []

    def open(self, path: str, lease: bool = False) -> Document:
        """Opens `path`. A `lease` is for a plugin that needs the document only for a while: it
        gives it back with `release`, which closes it unless somebody opened it without a lease."""
        key = self._require_key(path)
        with self._lock:
            existing = self._documents.get(key)
            if existing is not None:
                if not lease:
                    self._wanted.add(key)
                return existing
        try:
            text = (self._workspace.root / key).read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise NotTextError(key) from error
        language = self._languages.for_path(key)
        document = Document(
            key,
            language.name if language is not None else "",
            text,
            0,
        )
        with self._lock:
            existing = self._documents.get(key)
            if existing is not None:
                if not lease:
                    self._wanted.add(key)
                return existing
            self._documents[key] = document
            if not lease:
                self._wanted.add(key)
        self._notify("open", document)
        return document

    def open_text(self, path: str, language: str, text: str) -> Document:
        """A text that is no file, under a name no file has: what a language server is told of the code of a notebook."""
        document = Document(path, language, text, 0)
        with self._lock:
            self._documents[path] = document
            self._wanted.add(path)
            self._no_files.add(path)
        self._notify("open", document)
        return document

    def is_file(self, path: str) -> bool:
        with self._lock:
            return path not in self._no_files

    def change(self, path: str, text: str) -> Document:
        key = self._require_key(path)
        with self._lock:
            current = self._documents[key]
            document = Document(key, current.language, text, current.version + 1)
            self._documents[key] = document
        self._notify("change", document)
        return document

    def close(self, path: str) -> None:
        key = self._key(path)
        if key is None:
            return
        with self._lock:
            self._wanted.discard(key)
            self._no_files.discard(key)
            document = self._documents.pop(key, None)
        if document is not None:
            self._notify("close", document)

    def release(self, path: str) -> None:
        """Gives back a leased document: closed unless it was opened without a lease meanwhile."""
        key = self._key(path)
        with self._lock:
            wanted = key in self._wanted
        if key is not None and not wanted:
            self.close(key)

    def get(self, path: str) -> Document | None:
        key = self._key(path)
        if key is None:
            return None
        with self._lock:
            return self._documents.get(key)

    def texts(self) -> dict[str, str]:
        """Every open file's text now, by path."""
        with self._lock:
            documents = {path: document for path, document in self._documents.items() if path not in self._no_files}
        return {path: document.text for path, document in documents.items()}

    def observe(
        self, callback: Callable[[str, Document | None], None]
    ) -> Callable[[], None]:
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def _key(self, path: str) -> str | None:
        candidate = pathlib.Path(path)
        if not candidate.is_absolute():
            candidate = self._workspace.root / candidate
        try:
            relative = candidate.resolve().relative_to(self._workspace.root)
        except ValueError:
            return None
        return relative.as_posix()

    def _require_key(self, path: str) -> str:
        key = self._key(path)
        if key is None:
            raise ValueError(f"{path!r} is outside the workspace")
        return key

    def _notify(self, event: str, document: Document | None) -> None:
        for callback in list(self._observers):
            try:
                callback(event, document)
            except Exception:
                _LOGGER.exception("document observer failed")
