"""What the user's model server would write next, greyed at the caret once the typing rests; and the Settings page that names that
server. Held by the window, `w`. UI thread, but where it is said."""

from __future__ import annotations

import functools
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future

from candide.core.suggestions import NoAnswer, Place, Server, Suggester, may_be_sent

_REST_SECONDS = 0.3  # after the last letter
_TRIED = Place("def add(a, b):\n    return ", "\n")
_NO_SERVER = "Name a model server first"
_NOT_TRUSTED = "git, which says what files are private here, is not asked in a folder you do not trust"


class SuggestionsSide:
    def __init__(self, window):
        self.w = window
        self._suggester = Suggester()
        self._wait: threading.Timer | None = None
        self._said = ""  # what went wrong last: said once, not at each letter
        self._server: Server | None = None
        self._shown_in = None  # the document that had the last one

    def close(self) -> None:
        self._forget()
        self._suggester.close()

    def settings_changed(self, settings) -> None:
        server = Server.of(settings.suggestion_server) if settings.suggestions else None
        if server == self._server:
            return
        self._server, self._said = server, ""
        self._forget()
        if server is None and self._shown_in is not None:
            self._shown_in.suggest(0, 0, "")

    def switch(self) -> None:
        settings = self.w.core.settings
        if Server.of(settings.current.suggestion_server) is None:
            self.w._settings.show_suggestions()
            return
        self.w.switch("suggestions")
        self.w.status.value = "Text is suggested as you type" if settings.current.suggestions else "No text is suggested"

    def _forget(self) -> None:
        if self._wait is not None:
            self._wait.cancel()
            self._wait = None
            self._suggester.forget()

    def edited(self, path: str) -> None:
        if path != self.w._path or path in self.w._library or path == self.w._reloading or self.w._neovim.is_on:
            self._forget()
        else:
            self.typed(path, self.w._documents[path])

    def typed(self, path: str, document, above: Callable[[], str] = str) -> None:
        """In a file, in a cell of one or in a line to try: `above` gives the code that comes before."""
        self._forget()
        if self._server is None:
            return
        wait = self._wait = threading.Timer(_REST_SECONDS, lambda: self.w._post(lambda: self._ask(path, document, above, wait)))
        wait.daemon = True
        wait.start()

    def _ask(self, path: str, document, above: Callable[[], str], wait: threading.Timer) -> None:
        if self._wait is not wait or self._server is None or document.suggestion is not None or len(document.selections) > 1:
            return
        text, caret = document.text, document.caret
        if caret is None or not (place := Place.at(text, *caret)).is_open:
            return
        root, git = self.w.core.workspace.root, self.w._git.git
        if git is None and self.w._git.repository:
            self._say(NoAnswer(_NOT_TRUSTED))
            return
        may_send = lambda: may_be_sent(root, path) and not (git is not None and git.ignores(path))
        answer = self._suggester.ask(self._server, place.under(above()), may_send)
        answer.add_done_callback(lambda done: self.w._post(lambda: self._show(document, text, caret, wait, done)))

    def _show(self, document, text: str, caret: tuple[int, int], wait: threading.Timer, done: Future) -> None:
        if self._wait is not wait or done.cancelled():
            return
        if (error := done.exception()) is not None:
            self._say(error)
            return
        self._said = ""
        if document.caret == caret and document.text == text:
            self._shown_in = document
            document.suggest(*caret, done.result())

    def _say(self, error: BaseException) -> None:
        if not isinstance(error, NoAnswer):
            raise error
        if str(error) != self._said:
            self._said = str(error)
            self.w.status.value = f"No text is suggested: {error}"


class SuggestionsPage:
    """Of the Settings window: the server's address and the rest are kept once it was tried, so that one half typed is not asked."""

    def __init__(self, window, saved):
        self.w = window
        self._saved = saved  # (name, value) -> whether it could be
        self._tries = 0
        self._fields = {name: getattr(window, f"st_ai_{name}") for name in ("url", "model", "key_variable", "certificate")}
        window.st_suggestions.observe(lambda on: self._switched(bool(on)))
        window.st_ai_try.observe(lambda _clicks: self.keep())
        for field in self._fields.values():
            field.on_submit(lambda _text: self.keep())

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.widget(w.st_suggestions),
                vb.form(lambda: (
                    vb.form_row("Address", w.st_ai_url),
                    vb.form_row("Model", w.st_ai_model),
                    vb.form_row("Its key is in the variable", w.st_ai_key_variable),
                    vb.form_row("Certificate", w.st_ai_certificate),
                )),
                vb.hstack(lambda: (vb.widget(w.st_ai_said), vb.spacer(), vb.widget(w.st_ai_try))),
                vb.widget(w.st_ai_hint),
            )
        )

    def show(self, settings) -> None:
        self.w.st_suggestions.value = settings.suggestions
        for name, field in self._fields.items():
            field.value = settings.suggestion_server.get(name, "")
        self.w.st_ai_said.value = ""

    def _switched(self, on: bool) -> None:
        if on and Server.of(self.w.core.settings.current.suggestion_server) is None:
            self.w.st_ai_said.value = _NO_SERVER
        self._saved("suggestions", on)

    def keep(self) -> None:
        """Saved, then tried."""
        given = {name: text for name, field in self._fields.items() if (text := field.value.strip())}
        if not self._saved("suggestion_server", given):
            return
        server = Server.of(given)
        if server is None:
            self.w.st_ai_said.value = _NO_SERVER
            return
        self._tries += 1
        self.w.st_ai_said.value = "Asking it\u2026"
        suggester, begun = Suggester(), time.monotonic()
        suggester.ask(server, _TRIED).add_done_callback(functools.partial(self._tried, self._tries, suggester, begun))

    def _tried(self, tried: int, suggester: Suggester, begun: float, done: Future) -> None:
        """On the suggester's thread."""
        took = time.monotonic() - begun
        suggester.close()
        error = done.exception()
        said = str(error) if error is not None else f"It answers in {took:.1f} s: return {done.result().splitlines()[0]}" if done.result() else (
            "It answers, but suggests nothing: is its model one that fills in the middle of a text?"
        )
        self.w._post(lambda: setattr(self.w.st_ai_said, "value", said) if tried == self._tries else None)
