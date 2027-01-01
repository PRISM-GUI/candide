"""The offer to install the language server of a build file of the project, one for each build system it has, even when
Candide builds with another. Refused, it is not made again for this project. Logic thread. Held by the window, `w`."""

from __future__ import annotations

import functools
import threading

from candide.core import server_choice
from candide.core.build_system import languages_to_serve
from candide.core.languages import Language, Server
from candide.core.trust import Trust
from candide.ui.offers import Offer

KEY = "server."  # and the language's name
_OFFER = "Install {server} for {language} completion"


def offer_key(language: str) -> str:
    return f"{KEY}{language}"


class ServerOffer:
    def __init__(self, window):
        self.w = window
        self._looked: set[str] = set()  # languages looked at once: the files change often

    def files_changed(self) -> None:
        found = languages_to_serve(set(self.w.core.workspace.files()), self.w.core.languages)
        new = {name: path for name, path in found.items() if name not in self._looked}
        self._looked |= new.keys()
        languages = [(language, path) for name, path in new.items() if (language := self.w.core.languages.get(name)) and language.servers]
        if languages:
            threading.Thread(target=self._look, args=(languages,), name="candide-server-offer", daemon=True).start()

    def _look(self, languages: list[tuple[Language, str]]) -> None:
        """Aside: whether a program is there is asked of the disk."""
        missing = [(language, server, path) for language, path in languages
                   if not server_choice.installed(server := server_choice.chosen(language)) and server.installable]
        if missing:
            self.w._post(lambda: self._offer(missing))

    def _offer(self, missing: list[tuple[Language, Server, str]]) -> None:
        for language, server, path in missing:
            text = _OFFER.format(server=server.name, language=language.display_name)
            self.w._offers.make(Offer(
                offer_key(language.name), text, "Install", functools.partial(self._install, language, server, path), last=True,
            ))

    def _install(self, language: Language, server: Server, path: str) -> None:
        future = self.w._install(language.name, server.name)
        if future is not None:
            future.add_done_callback(lambda done: self._installed(done, language.name, path))

    def _installed(self, done, language: str, path: str) -> None:
        """On the installer's thread: the server starts with the build file, as it would have with the project."""
        if done.cancelled() or done.exception() is not None or not Trust().trusts(self.w.core.workspace.root):
            return
        provider = self.w.core.code_model.provider_of(language)
        if provider is not None and hasattr(provider, "wake"):
            provider.wake(path)
