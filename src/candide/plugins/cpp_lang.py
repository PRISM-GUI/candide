"""C and C++: clangd, with the active build folder's compile_commands.json, and the assembly of a file's lines."""

from __future__ import annotations

import pathlib
from collections.abc import Sequence
from functools import partial

from candide.core.core import Core
from candide.core.workspace import BuildFolder
from candide.plugins.assembly import Assembler
from candide.plugins.binary_sizes import BinarySizes
from candide.plugins.lsp_language import LspLanguage, Spec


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
    plugin = LspLanguage(core, Spec("cpp", arguments=partial(_arguments, core)))
    core.assembler = Assembler(core)
    BinarySizes(core)
    return plugin.stop
