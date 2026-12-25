"""C and C++: clangd, with the active build folder's compile_commands.json, and the assembly of a file's lines."""

from __future__ import annotations

from candide.core.core import Core
from candide.core.workspace import BuildFolder
from candide.plugins.assembly import Assembler
from candide.plugins.binary_sizes import BinarySizes
from candide.plugins.lsp_language import LspLanguage, Spec


def _arguments(folder: BuildFolder | None) -> list[str]:
    return [f"--compile-commands-dir={folder.path}"] if folder is not None else []


def activate(core: Core):
    plugin = LspLanguage(core, Spec("cpp", arguments=_arguments))
    core.assembler = Assembler(core)
    BinarySizes(core)
    return plugin.stop
