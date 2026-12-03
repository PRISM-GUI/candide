"""C and C++ through clangd, with the active build folder's compile_commands.json."""

from __future__ import annotations

from candide.core.core import Core
from candide.core.languages import Server
from candide.core.workspace import BuildFolder
from candide.plugins.lsp_language import LspLanguage, Spec


def _arguments(folder: BuildFolder | None) -> list[str]:
    return [f"--compile-commands-dir={folder.path}"] if folder is not None else []


def activate(core: Core):
    plugin = LspLanguage(core, Spec("cpp", arguments=_arguments))
    return plugin.stop
