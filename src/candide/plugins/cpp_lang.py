"""C and C++: clangd, with the active build folder's compile_commands.json, and the assembly of a file's lines."""

from __future__ import annotations

import pathlib
from collections.abc import Sequence
from functools import partial
from typing import TYPE_CHECKING

from candide.core.core import Core
from candide.core.workspace import BuildFolder
from candide.plugins.assembly import Assembler
from candide.plugins.binary_sizes import BinarySizes
from candide.plugins.lsp_language import LspLanguage, Spec

if TYPE_CHECKING:
    from candide.lsp.session import Diagnostic

# Of the command that compiles the file, on its first line: options of GCC or of another version, which clangd does not
# know. The compiler that builds the project is the one to say whether they are right.
_OF_THE_COMMAND = ("drv_unknown_argument", "drv_unsupported_opt", "-Wunknown-warning-option", "-Wunused-command-line-argument")


class CppLanguage(LspLanguage):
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
