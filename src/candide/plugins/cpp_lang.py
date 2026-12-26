"""C and C++: clangd, with the active build folder's compile_commands.json, and the assembly of a file's lines."""

from __future__ import annotations

import hashlib
import pathlib
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING

from candide.core.core import Core
from candide.core.workspace import BuildFolder
from candide.plugins.assembly import Assembler
from candide.plugins.binary_sizes import BinarySizes
from candide.plugins.compile_commands import HeaderCommands, commands_file
from candide.plugins.lsp_language import LspLanguage, Spec

if TYPE_CHECKING:
    from candide.core.documents import Document
    from candide.lsp.session import Diagnostic, LspSession

_COMMANDS = "compilationDatabaseChanges"  # clangd's own: https://clangd.llvm.org/extensions#compilation-commands

# Of the command that compiles the file, on its first line: options of GCC or of another version, which clangd does not
# know. The compiler that builds the project is the one to say whether they are right.
_OF_THE_COMMAND = ("drv_unknown_argument", "drv_unsupported_opt", "-Wunknown-warning-option", "-Wunused-command-line-argument")


class CppLanguage(LspLanguage):
    def __init__(self, core: Core, spec: Spec):
        self._headers = HeaderCommands(core, self._tell_commands)
        self._told: LspSession | None = None  # the newest session, also while it starts
        super().__init__(core, spec)

    def stop(self) -> None:
        self._headers.stop()
        super().stop()

    def _document_event(self, event: str, document: Document | None) -> None:
        if document is not None and document.language == self._spec.language and self._core.documents.is_file(document.path):
            if event == "open":
                self._headers.opened(document.path)  # before the server reads it
            elif event == "close":
                self._headers.closed(document.path)
        super()._document_event(event, document)

    def _start_session(self) -> LspSession | None:
        session = super()._start_session()
        if session is not None:
            self._told = session
            self._tell_commands(self._headers.of_open())
        return session

    def _read_of_build(self) -> str:
        """clangd looks at the commands again only when a file is edited."""
        return hashlib.sha256((self._core.runner.read_text(commands_file(self._core)) or "").encode()).hexdigest()

    def _tell_commands(self, commands: dict[str, dict]) -> None:
        if commands and self._told is not None:
            self._told.configure({_COMMANDS: commands})

    def _publish_diagnostics(self, path: str, version: int | None, items: list[Diagnostic]) -> None:
        super()._publish_diagnostics(path, version, [item for item in items if not item.code.startswith(_OF_THE_COMMAND)])


def _arguments(core: Core, folder: BuildFolder | None) -> list[str]:
    if folder is None:
        said = core.compile_commands
        return [] if said is None else _told(said.folder, said.compilers)
    if folder.compile_commands is None:  # Cargo writes none
        return []
    return _told(folder.path, [] if core.firmware is None else core.firmware.compilers(folder.path))


def _told(folder: pathlib.Path, compilers: Sequence[str]) -> list[str]:
    """clangd asks these compilers where their headers are: it does not know those of another processor."""
    return [f"--compile-commands-dir={folder}", *([f"--query-driver={','.join(compilers)}"] if compilers else [])]


def activate(core: Core):
    plugin = CppLanguage(core, Spec("cpp", arguments=partial(_arguments, core)))
    core.assembler = Assembler(core)
    BinarySizes(core)
    return plugin.stop
