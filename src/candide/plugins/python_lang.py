from __future__ import annotations

import concurrent.futures
import logging
import pathlib
import shutil
import sys

from candide.core.code_model import Completion
from candide.core.core import Core
from candide.core.documents import Document
from candide.core.facts import Fact
from candide.core.languages import Languages
from candide.core.location import Location
from candide.lsp.session import Diagnostic, LspSession

_LOGGER = logging.getLogger(__name__)

SOURCE = "lsp:python"
LANGUAGE = "python"


def _language_server(languages: Languages, name: str) -> list[str]:
    bundle = languages.get(name)
    command = list(bundle.server) if bundle is not None and bundle.server else []
    if not command:
        command = ["basedpyright-langserver", "--stdio"]
    executable = shutil.which(command[0]) or str(
        pathlib.Path(sys.executable).with_name(command[0])
    )
    return [executable, *command[1:]]


def _answered(value):
    future: concurrent.futures.Future = concurrent.futures.Future()
    future.set_result(value)
    return future


class PythonLanguage:
    def __init__(self, core: Core):
        self._core = core
        self._session: LspSession | None = None
        self._open: dict[str, Document] = {}
        core.facts.clear(SOURCE)
        self._unsubscribe_documents = core.documents.observe(self._document_event)
        self._unsubscribe_build = core.workspace.observe_build(self._build_changed)
        core.code_model.add_provider(LANGUAGE, self)
        core.commands.command("diagnostics.list")(self._diagnostics_list)

    def stop(self) -> None:
        self._unsubscribe_documents()
        self._unsubscribe_build()
        session, self._session = self._session, None
        if session is not None:
            session.stop()

    def definition(self, loc: Location) -> list[Location]:
        return self._session.definition(loc) if self._session is not None else []

    def hover(self, loc: Location) -> str | None:
        return self._session.hover(loc) if self._session is not None else None

    def completions(self, loc: Location) -> list[Completion]:
        return self._session.completions(loc) if self._session is not None else []

    def definition_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Location]]:
        if self._session is None:
            return _answered([])
        return self._session.definition_async(loc)

    def hover_async(self, loc: Location) -> concurrent.futures.Future[str | None]:
        if self._session is None:
            return _answered(None)
        return self._session.hover_async(loc)

    def completions_async(
        self, loc: Location
    ) -> concurrent.futures.Future[list[Completion]]:
        if self._session is None:
            return _answered([])
        return self._session.completions_async(loc)

    def _document_event(self, event: str, document: Document | None) -> None:
        if document is None or document.language != LANGUAGE:
            return
        if event == "open":
            self._open[document.path] = document
            self._ensure_session().open(
                document.path, document.language, document.text, document.version
            )
        elif event == "change":
            self._open[document.path] = document
            if self._session is not None:
                self._session.change(document.path, document.text, document.version)
        elif event == "close":
            self._open.pop(document.path, None)
            if self._session is not None:
                self._session.close(document.path)

    def _ensure_session(self) -> LspSession:
        if self._session is None:
            session = LspSession(
                _language_server(self._core.languages, LANGUAGE),
                self._core.workspace.root,
                self._settings(),
                self._publish_diagnostics,
                self._status,
                language=LANGUAGE,
            )
            session.start()
            self._session = session
        return self._session

    def _settings(self) -> dict:
        folder = self._core.workspace.active_build
        paths = (
            [str(path) for path in folder.python_paths] if folder is not None else []
        )
        bundle = self._core.languages.get(LANGUAGE)
        settings = dict(bundle.server_settings) if bundle is not None else {}
        for section in ("basedpyright", "python"):
            analysis = settings.setdefault(section, {}).setdefault("analysis", {})
            analysis["extraPaths"] = paths
        return settings

    def _build_changed(self, folder) -> None:
        if self._session is None:
            return
        old, self._session = self._session, None
        old.stop()
        if not self._open:
            return
        session = self._ensure_session()
        for document in list(self._open.values()):
            session.open(
                document.path, document.language, document.text, document.version
            )

    def _publish_diagnostics(
        self, path: str, version: int | None, items: list[Diagnostic]
    ) -> None:
        facts = [
            Fact(
                kind="diagnostic",
                location=Location(path, item.range),
                source=SOURCE,
                version=version,
                message=item.message,
                data={"severity": item.severity},
            )
            for item in items
        ]
        self._core.facts.replace(SOURCE, path, facts)

    def _status(self, message: str) -> None:
        _LOGGER.warning("%s", message)

    def _diagnostics_list(self, path: str | None = None) -> list[dict]:
        """List the diagnostics, optionally for one path."""
        rows = self._core.facts.query(
            "select path, start_line, start_char, end_line, end_char, version, message, "
            "json_extract_string(data, '$.severity') as severity "
            "from facts where kind = 'diagnostic' order by path, start_line, start_char"
        )
        if path is None:
            return rows
        return [row for row in rows if row["path"] == path]


def activate(core: Core) -> PythonLanguage:
    plugin = PythonLanguage(core)
    return plugin.stop
