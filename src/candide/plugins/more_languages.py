"""The languages a toml of `candide.languages` says all of: their server and formatters, with no code of their own. The
servers of the project's build files start with it, in a folder the user trusts: each build system's, when it has
several."""

from __future__ import annotations

import threading

from candide.core import server_choice
from candide.core.build_system import languages_to_serve
from candide.core.core import Core
from candide.core.trust import Trust
from candide.plugins.lsp_language import LspLanguage, Spec

_WITH_A_PLUGIN = {"python", "cpp", "arduino", "verilog", "vhdl"}
_LOOK_SECONDS = 1.0  # between two looks at whether the project has settled, or was closed meanwhile


def activate(core: Core):
    served = {
        language.name: LspLanguage(core, Spec(language.name, follows_build=False))
        for language in core.languages.all()
        if language.name not in _WITH_A_PLUGIN and (language.servers or language.formatters)
    }
    stopped = threading.Event()
    threading.Thread(target=_start_build_servers, args=(core, served, stopped), name="candide-build-servers", daemon=True).start()

    def stop() -> None:
        stopped.set()
        for language in served.values():
            language.stop()

    return stop


def _start_build_servers(core: Core, served: dict[str, LspLanguage], stopped: threading.Event) -> None:
    """Once the window has opened with its files: a project in the background, or an agent's copy, starts none."""
    while not core.settled.wait(_LOOK_SECONDS):
        if stopped.is_set():
            return
    if stopped.is_set() or core.window is None or not Trust().trusts(core.workspace.root):
        return
    for language, path in languages_to_serve(set(core.workspace.files()), core.languages).items():
        if (provider := served.get(language)) is not None and _installed(core, language):
            provider.wake(path)


def _installed(core: Core, name: str) -> bool:
    language = core.languages.get(name)
    return language is not None and bool(language.servers) and server_choice.installed(server_choice.chosen(language))
