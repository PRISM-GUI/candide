from __future__ import annotations

import concurrent.futures
import copy
import functools
import pathlib
import sys
import threading
from collections.abc import Sequence

from candide.core.code_model import HierarchyItem
from candide.core.core import Core
from candide.core.files import project_text
from candide.core.languages import Server
from candide.core.location import Location
from candide.core.python_classes import subclasses
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, project_python
from candide.plugins.lsp_language import (
    LspLanguage,
    Spec,
    choose_formatter,
    choose_server,
    install_server,
    update_servers,
)
from candide.plugins.open_scripts import OpenScripts

LANGUAGE = "python"
# the servers whose analysis.extraPaths comes from the build folder
EXTRA_PATHS_SERVERS = ("basedpyright", "pyright")


class PythonLanguage(LspLanguage):
    def __init__(self, core: Core):
        self._scripts = OpenScripts(core, self.restart)
        self._stopping = threading.Event()
        self._reader = concurrent.futures.ThreadPoolExecutor(1)
        super().__init__(core, Spec(LANGUAGE, settings=self._settings))

    def _settings(self, core: Core, folder: BuildFolder | None, server: Server) -> dict:
        return _settings(core, folder, server, self._scripts.packages())

    def stop(self) -> None:
        self._stopping.set()
        self._scripts.stop()
        super().stop()
        self._reader.shutdown(cancel_futures=True)

    def subtypes_async(self, loc: Location) -> concurrent.futures.Future[list[HierarchyItem]]:
        """The server's answer when it has one, else what the project's sources say."""
        session = self._running
        if session is not None and session.tells_types:
            return super().subtypes_async(loc)
        return self._reader.submit(self._subclasses, loc)

    def _subclasses(self, loc: Location) -> list[HierarchyItem]:
        workspace, texts = self._core.workspace, self._core.documents.texts()
        read = functools.partial(project_text, workspace.root, texts)
        return subclasses(workspace.files(), read, loc.path, loc.range.start.line, self._stopping.is_set)


def _settings(core: Core, folder: BuildFolder | None, server: Server, of_scripts: Sequence[pathlib.Path] = ()) -> dict:
    """`of_scripts`: folders of packages, for a project without an environment."""
    settings = copy.deepcopy(server.settings)
    if server.name not in EXTRA_PATHS_SERVERS:
        return settings
    python = project_python(core.workspace.root)
    # The checker runs this Python to find its packages: only a trusted folder's own.
    has_its_own = python != pathlib.Path(sys.executable)
    if has_its_own and Trust().trusts(core.workspace.root):
        settings.setdefault("python", {})["pythonPath"] = str(python)
    built = folder.python_paths if folder is not None else []
    paths = [str(path) for path in (*built, *(() if has_its_own else of_scripts))]
    for section in ("basedpyright", "python"):
        analysis = settings.setdefault(section, {}).setdefault("analysis", {})
        analysis["extraPaths"] = paths
    return settings


def _diagnostics_list(core: Core):
    def diagnostics_list(path: str | None = None) -> list[dict]:
        """List the diagnostics, optionally for one path."""
        rows = core.facts.query(
            "select path, start_line, start_char, end_line, end_char, version, message, "
            "json_extract_string(data, '$.severity') as severity "
            "from facts where kind = 'diagnostic' order by path, start_line, start_char"
        )
        if path is None:
            return rows
        return [row for row in rows if row["path"] == path]

    return diagnostics_list


def _choose_server_command(core: Core):
    def choose_language_server(language: str = "", server: str = "") -> str:
        """Choose Language Server\u2026: uses `server` for `language` and restarts its server."""
        choose_server(core, language, server)
        return f"{language}: {server}"

    return choose_language_server


def _choose_formatter_command(core: Core):
    def choose_language_formatter(language: str, formatter: str) -> str:
        """What formats the files of `language`, by command and on save ("nothing": none of them); a missing one is
        installed into Candide's tools environment."""
        return choose_formatter(core, language, formatter)

    return choose_language_formatter


def _install_server_command(core: Core):
    def install_language_server(language: str = "", server: str = "") -> str:
        """Install Language Server\u2026: installs `server` (the chosen one by default) for `language`
        into Candide's tools environment, and uses it."""
        return install_server(core, language, server)

    return install_language_server


def _update_servers_command(core: Core):
    def update_language_servers() -> str:
        """Update Language Servers: upgrades the servers and formatters installed in Candide's tools
        environment and restarts the running ones that changed."""
        return update_servers(core)

    return update_language_servers


def activate(core: Core):
    plugin = PythonLanguage(core)
    # simplify: the Python plugin owns the language-neutral commands (diagnostics.list and the
    # language.* server commands); move them to the core when a build has no Python plugin.
    core.commands.command("diagnostics.list")(_diagnostics_list(core))
    core.commands.command("language.choose_server", mutating=True)(
        _choose_server_command(core)
    )
    core.commands.command("language.choose_formatter", mutating=True)(_choose_formatter_command(core))
    core.commands.command("language.install_server", mutating=True)(
        _install_server_command(core)
    )
    core.commands.command("language.update_servers", mutating=True)(
        _update_servers_command(core)
    )
    return plugin.stop
