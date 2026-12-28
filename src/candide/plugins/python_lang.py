from __future__ import annotations

import concurrent.futures
import copy
import dataclasses
import functools
import pathlib
import sys
import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING

from candide.core.board_names import is_worth_telling
from candide.core.code_model import HierarchyItem
from candide.core.core import Core
from candide.core.files import project_text
from candide.core.languages import Server
from candide.core.location import Location
from candide.core.python_checks import CONFIGURATIONS, CompiledNames, EVERYTHING, QUIET, is_a_guess, is_sure, names_a_module, uses_a_type_checker
from candide.core.python_classes import subclasses
from candide.core.pyright_settings import PyrightSettings, pyright_settings
from candide.core.trust import Trust
from candide.core.workspace import BuildFolder, project_python
from candide.plugins.build_model import importable_from
from candide.plugins.hdl_cocotb import packages_of_the_tools
from candide.plugins.hdl_project import VERILOG, VHDL, language_of
from candide.plugins.lsp_language import (
    LspLanguage,
    Spec,
    choose_formatter,
    choose_server,
    install_server,
    update_servers,
)
from candide.plugins.open_scripts import OpenScripts

if TYPE_CHECKING:
    from candide.lsp.session import Diagnostic

LANGUAGE = "python"
# the servers whose analysis.extraPaths comes from the build folder
EXTRA_PATHS_SERVERS = ("basedpyright", "pyright")


_TRANSLATES = '"_" is not defined'  # what gettext puts among the names of Python as the program starts


class PythonLanguage(LspLanguage):
    def __init__(self, core: Core):
        self._scripts = OpenScripts(core, self.restart)
        self._stopping = threading.Event()
        self._reader = concurrent.futures.ThreadPoolExecutor(1)
        self._everything = _wants_everything(core)
        self._asked = pyright_settings(core.workspace.root)
        self._of_the_board = core.board_names.stubs, core.board_names.folders
        super().__init__(core, Spec(LANGUAGE, settings=self._settings))
        self._unsubscribe_settings = core.settings.observe(lambda _settings: self._follow_the_wish())
        self._unsubscribe_names = core.board_names.observe(self._names_changed)

    def _settings(self, core: Core, folder: BuildFolder | None, server: Server) -> dict:
        self._everything = _wants_everything(core)
        return _settings(core, folder, server, self._scripts.packages(), self._everything)

    def _names_changed(self) -> None:
        """The names of the board's modules came or went: where the server looks for modules changed, so it starts again."""
        asked = self._core.board_names.stubs, self._core.board_names.folders
        if not self._stopping.is_set() and asked != self._of_the_board:
            self._of_the_board = asked
            self._reader.submit(self.restart)

    def _files_changed(self, paths: set[str]) -> None:
        super()._files_changed(paths)
        if not CONFIGURATIONS.isdisjoint(paths):
            self._asked = pyright_settings(self._core.workspace.root)
            self._follow_the_wish()

    def _follow_the_wish(self) -> None:
        if _wants_everything(self._core) != self._everything and not self._stopping.is_set():
            self._everything = not self._everything
            self._reader.submit(self.restart)

    def _publish_diagnostics(self, path: str, version: int | None, items: list[Diagnostic]) -> None:
        read = functools.partial(project_text, self._core.workspace.root, self._core.documents.texts())
        text = read(path) or ""
        if self._asked is not None:
            items = _as_pyright(items, self._asked, text)
        items = [item for item in items if item.message != _TRANSLATES]
        if not self._everything or not self._checks(path):
            files = self._core.workspace.files()
            compiled = CompiledNames(files, read)
            items = [
                item for item in items
                if is_sure(item.code) and not is_a_guess(item.message) and not names_a_module(item.message, files) and not compiled.may_hold(item.message, path, item.range.start.line)
            ]
        if self._core.board_names.there:
            items = self._as_the_board_knows_it(path, text, items)
        super()._publish_diagnostics(path, version, items)

    def _as_the_board_knows_it(self, path: str, text: str, items: list[Diagnostic]) -> list[Diagnostic]:
        """Only what is a real mistake, where the names of the board, or their absence, would make one of another."""
        names = self._core.board_names
        board = names.is_for_board(path)
        stubs = names.are_known if board else names.stubs is not None
        return [item for item in items if is_worth_telling(item.code, item.message, item.range.start.line, text, for_board=board, with_stubs=stubs)]

    def _checks(self, path: str) -> bool:
        """Whether the project has its types checked in this file, or the user in all."""
        return self._asked is None or self._core.settings.current.python_types or self._asked.looks_at(path)

    def stop(self) -> None:
        self._unsubscribe_settings()
        self._unsubscribe_names()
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


def _as_pyright(items: list[Diagnostic], asked: PyrightSettings, text: str) -> list[Diagnostic]:
    left_out = asked.left_out(text)
    kept = (item for item in items if item.code not in left_out)
    return [dataclasses.replace(item, severity="hint") if asked.only_hints(item.code) else item for item in kept]


def _wants_everything(core: Core) -> bool:
    return core.settings.current.python_types or uses_a_type_checker(core.workspace.root)


def _settings(
    core: Core, folder: BuildFolder | None, server: Server, of_scripts: Sequence[pathlib.Path] = (), everything: bool = True
) -> dict:
    """`of_scripts`: folders of packages, for a project without an environment. `everything`: type errors too."""
    settings = copy.deepcopy(server.settings)
    if server.name not in EXTRA_PATHS_SERVERS:
        return settings
    python = project_python(core.workspace.root)
    # The checker runs this Python to find its packages: only a trusted folder's own.
    has_its_own = python != pathlib.Path(sys.executable)
    if has_its_own and Trust().trusts(core.workspace.root):
        settings.setdefault("python", {})["pythonPath"] = str(python)
    built = importable_from(folder.python_paths) if folder is not None else []
    built = [*built, *(packages_of_the_tools(core.workspace.root) if _describes_hardware(core) else ())]
    paths = [str(path) for path in (*built, *(() if has_its_own else of_scripts))]
    # The stubs of a board take the place of the standard library, in every file of the project: one server has one of them.
    stubs = core.board_names.stubs
    paths = [*([str(stubs)] if stubs is not None else []), *map(str, core.board_names.folders), *paths]
    for section in ("basedpyright", "python"):
        analysis = settings.setdefault(section, {}).setdefault("analysis", {})
        analysis["extraPaths"] = paths
        if stubs is not None:
            analysis["typeshedPaths"] = [str(stubs)]
        analysis.update(EVERYTHING if everything else QUIET)  # what the project itself says still wins
    return settings


def _describes_hardware(core: Core) -> bool:
    return any(language_of(path) in (VHDL, VERILOG) for path in core.workspace.files())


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
