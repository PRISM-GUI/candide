"""The languages a toml of `candide.languages` says all of: their server and formatters, with no code of their own."""

from __future__ import annotations

from candide.core.core import Core
from candide.plugins.lsp_language import LspLanguage, Spec

_WITH_A_PLUGIN = {"python", "cpp", "arduino", "verilog", "vhdl"}


def activate(core: Core):
    served = [
        LspLanguage(core, Spec(language.name, follows_build=False))
        for language in core.languages.all()
        if language.name not in _WITH_A_PLUGIN and (language.servers or language.formatters)
    ]

    def stop() -> None:
        for language in served:
            language.stop()

    return stop
