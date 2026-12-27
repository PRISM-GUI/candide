"""The requests of an `.http` file: the words above each one that send it, and the answer beside the code. Nothing is sent
until the user clicks one of them, or asks for the menu item."""

from __future__ import annotations

import concurrent.futures
import functools
import pathlib
import threading
from dataclasses import dataclass

import prism
from prism import icons

from candide.core import http_file, http_send
from candide.plugins.http_requests import ENVIRONMENTS
from candide.ui import panel_icons

SEND = "Send"
_WITH = "With: "
_NONE = "none"  # what the second word reads once the user chose no environment
ANSWER, HEADERS, WENT = "Answer", "Headers", "What was sent"
VIEWS = (ANSWER, HEADERS, WENT)
_SENDING = "Sending\u2026"
_SCRIPT = ", its script was not run"
_AFTER_TYPING = 0.4  # seconds without a key before the words above the requests are read again
_HIDDEN = ("authorization", "proxy-authorization", "cookie")  # their values are not shown
_ENDINGS = (".http", ".rest")


@dataclass
class _Look:
    """What one `.http` file shows beside its code, and what it gave last. Another file takes it once its tab is closed: a window keeps
    the fields it made."""

    path: str
    shown: object  # whether the answer is in sight
    said: object  # its line: the status, how long, how big, and what was asked; else why nothing came
    waiting: object  # whether the answer is on its way
    stop: object
    hide: object
    choice: object  # Answer, Headers or What was sent
    document: object  # the text below
    answer: http_send.Answer | None = None
    sent: http_send.Sent | None = None
    script: bool = False  # whether the request had a script, which was not run


class HttpRequests:
    """Held by the window, `w`. Its thread only, but for what a worker runs."""

    def __init__(self, window):
        self.w = window
        self._looks: dict[str, _Look] = {}
        self._spare: list[_Look] = []
        self._chosen: dict[str, str] = {}  # the environment of each file, for the time of the window
        self._running: dict[str, http_send.Sending] = {}
        self._reading: dict[str, threading.Timer] = {}
        self._told: dict[str, str] = {}  # what was said of the environments of each file
        self._made = 0
        self._stopped = False

    # Its tab

    def takes(self, path: str | None) -> bool:
        return path is not None and path.endswith(_ENDINGS) and path in self.w._documents and path not in self.w._library

    def build(self, vb, path: str, document) -> None:
        look = self._look(path)
        vb.code_editor(document, preview=lambda beside: self._build_answer(beside, look), preview_shown=look.shown, preview_button="")

    def _build_answer(self, vb, look: _Look) -> None:
        def row() -> None:
            vb.widget(look.said)
            vb.spacer()
            vb.visible_if(look.waiting, lambda: vb.widget(look.stop))
            vb.widget(look.hide)

        def below() -> None:
            vb.hstack(lambda: (vb.widget(look.choice), vb.spacer()))
            vb.code_editor(look.document, read_only=True, minimap=False, grows=True, line_numbers=False)

        vb.vstack(lambda: (vb.hstack(row), below()))

    def read(self, path: str) -> None:
        """The words above each request, as the file is now."""
        if not self.takes(path) or self._stopped or self.w.core.http is None:
            return
        document = self.w._documents[path]
        document.set_semantic_spans(http_file.colours(document.text))
        reading = self.w.core.http.read(path, document.text)
        self._write_words(path, self._words(path, reading.environments), reading.requests)
        self._say_trouble(path, reading.trouble)

    def edited(self, path: str) -> None:
        """Read again once the user has stopped typing."""
        if not self.takes(path) or self._stopped:
            return
        if (before := self._reading.pop(path, None)) is not None:
            before.cancel()
        timer = threading.Timer(_AFTER_TYPING, lambda: self.w._post(lambda: self.read(path)))
        timer.daemon = True
        self._reading[path] = timer
        timer.start()

    def closed(self, path: str) -> None:
        """Its tab is: what it shows goes with it, and an answer still on its way is not shown anywhere."""
        self._stop(path)
        if (look := self._looks.pop(path, None)) is not None:
            self._empty(look)
            self._spare.append(look)
        self._chosen.pop(path, None)
        self._told.pop(path, None)
        if (timer := self._reading.pop(path, None)) is not None:
            timer.cancel()

    def files_changed(self, paths) -> None:
        """An environment was added or changed: the words above the requests name it."""
        if any(pathlib.PurePath(path).name in ENVIRONMENTS for path in paths):
            for path in list(self._told):
                self.read(path)

    def paths(self) -> list[str]:
        return list(self._told)

    def moved(self, old: str, new: str) -> None:
        """The file has another name, and a tab of its own."""
        if old in self._chosen:
            self._chosen[new] = self._chosen[old]
        self.closed(old)
        self.read(new)

    def close(self) -> None:
        """What runs is stopped, and not waited for."""
        self._stopped = True
        for timer in self._reading.values():
            timer.cancel()
        self._reading.clear()
        for sending in list(self._running.values()):
            sending.stop()
        self._running.clear()

    # Sending

    def send_shown(self) -> None:
        """The request the caret is in, or the first one, of the file in front."""
        path = self.w._path
        if not self.takes(path):
            self.w.status.value = "No web requests file is in front"
            return
        document = self.w._documents[path]
        requests = http_file.requests_of(document.text)
        if not requests:
            self.w.status.value = "There is no request in this file"
            return
        self._send(path, next((at for at, each in enumerate(requests) if each.first <= document.caret[0]), 0))

    def _send(self, path: str, at: int) -> None:
        """On a thread of its own: the window never waits, and a second Send stops the first."""
        plugin, document = self.w.core.http, self.w._documents.get(path)
        if plugin is None or document is None or self._stopped:
            return
        requests = http_file.requests_of(document.text)
        if at >= len(requests):
            return
        self._stop(path)
        look = self._look(path)
        look.shown.value = True
        look.waiting.value = True
        look.said.value = _SENDING
        look.choice.value = ANSWER
        try:
            sending = plugin.sending(path, document.text, requests[at], self._choice(path, self._environments(path)))
        except http_file.HttpError as error:
            self._nothing(look, str(error))
            return
        look.sent, look.script = sending.sent, requests[at].has_script
        self._running[path] = sending
        done: concurrent.futures.Future = concurrent.futures.Future()
        done.add_done_callback(lambda done: self.w._post(lambda: self._sent(path, sending, done)))
        # A thread of its own, that leaving Candide does not wait for: a server that is not there takes long to say so.
        threading.Thread(target=_run, args=(sending, done), name="candide-http", daemon=True).start()

    def _sent(self, path: str, sending: http_send.Sending, done: concurrent.futures.Future) -> None:
        """Once there is an answer, or a reason there is none."""
        if self._running.get(path) is not sending:
            return  # another Send took its place, or its tab closed
        del self._running[path]
        if self._stopped or not self.takes(path):
            return  # its tab closed meanwhile: nothing is shown, and nothing raises
        look = self._look(path)
        look.waiting.value = False
        if (error := done.exception()) is not None:
            self._nothing(look, str(error))
            return
        look.answer = done.result()
        look.said.value = _said_of(look)
        self._show(look)

    def _nothing(self, look: _Look, why: str) -> None:
        """The reason is on the line above, and what is below stays empty."""
        look.waiting.value = False
        look.answer = None
        look.said.value = why
        self._fill(look, "", "")

    def _stop(self, path: str) -> None:
        """The one that runs is asked to end, and not waited for: looking for a server's name cannot be cut short."""
        if (sending := self._running.pop(path, None)) is not None:
            sending.stop()

    def _stopped_by_hand(self, look: _Look) -> None:
        if look.path in self._running:
            self._stop(look.path)
            self._nothing(look, "Stopped")

    def _empty(self, look: _Look) -> None:
        self._nothing(look, "")
        look.shown.value = False
        look.sent, look.script = None, False

    # What it shows

    def _show(self, look: _Look) -> None:
        """The text below follows Answer, Headers or What was sent."""
        text, language = self._view_of(look)
        self._fill(look, text, language)

    def _fill(self, look: _Look, text: str, language: str) -> None:
        look.document.set_text(text)
        look.document.set_language(language)

    def _view_of(self, look: _Look) -> tuple[str, str]:
        if look.answer is None:
            return "", ""
        if look.choice.value == HEADERS:
            return _headers_of(look.answer), ""
        if look.choice.value == WENT:
            return _as_sent(look.sent), ""
        return http_send.shown_body(look.answer)

    def _look(self, path: str) -> _Look:
        if path not in self._looks and self._spare:
            self._looks[path] = self._spare.pop()
            self._looks[path].path = path
        if path not in self._looks:
            self._made += 1
            made = lambda descriptor, what: self.w.new_field(descriptor, f"http_{self._made}_{what}")
            look = _Look(
                path,
                made(prism.field(False), "shown"),
                made(prism.label(""), "said"),
                made(prism.field(False), "waiting"),
                made(prism.button(panel_icons.STOP, flat=True, tooltip="Stop waiting for the answer"), "stop"),
                made(prism.button(icons.close, flat=True, tooltip="Hide the answer: sending shows it again"), "hide"),
                made(prism.choice(list(VIEWS), default=ANSWER), "view"),
                self.w.new_document(""),
            )
            look.stop.observe(lambda _clicks: self._stopped_by_hand(look))
            look.hide.observe(lambda _clicks: setattr(look.shown, "value", False))
            look.choice.observe(lambda _view: self._show(look))
            self._looks[path] = look
        return self._looks[path]

    # The words above the requests

    def _write_words(self, path: str, words: list[str], requests: tuple) -> None:
        document = self.w._documents[path]
        document.set_phantom_lines([(each.first, "header", words, at) for at, each in enumerate(requests)])
        if requests:
            document.set_phantom_click(lambda at, word: self._word_clicked(path, at, word))

    def _word_clicked(self, path: str, at: int, word: str) -> None:
        if word == SEND:
            self._send(path, at)
        else:
            self._choose_environment(path)

    def _words(self, path: str, environments: tuple[str, ...]) -> list[str]:
        if not environments:
            return [SEND]
        return [SEND, f"{_WITH}{self._choice(path, environments) or _NONE}"]

    def _choose_environment(self, path: str) -> None:
        """Which of the file's environments to send with; the first row is no environment at all."""
        environments = self._environments(path)
        if not environments:
            return
        rows = [("No environment", functools.partial(self._keep, path, ""))]
        rows += [(name, functools.partial(self._keep, path, name)) for name in environments]
        self.w._quick.choose(rows, "Send with which environment?")

    def _keep(self, path: str, environment: str) -> None:
        self._chosen[path] = environment
        self.read(path)

    def _choice(self, path: str, environments: tuple[str, ...]) -> str:
        """What it is sent with: what the user chose, else the first environment of the file."""
        if path in self._chosen:
            return self._chosen[path]
        return environments[0] if environments else ""

    def _environments(self, path: str) -> tuple[str, ...]:
        plugin = self.w.core.http
        return () if plugin is None else tuple(plugin.environments(path))

    def _say_trouble(self, path: str, trouble: str) -> None:
        """A file of environments that is not JSON is said once, not at each key."""
        if self._told.get(path) != trouble:
            self._told[path] = trouble
            if trouble:
                self.w.status.value = trouble


def _run(sending: http_send.Sending, done: concurrent.futures.Future) -> None:
    try:
        done.set_result(sending.run())
    except Exception as error:  # said beside the request
        done.set_exception(error)


def _said_of(look: _Look) -> str:
    """`200 OK, 132 ms, 1.2 KB: GET http://127.0.0.1:8000/missions`, as the line above the answer reads."""
    answer = look.answer
    millis = max(1, round(answer.seconds * 1000))
    said = f"{answer.status} {answer.reason}, {millis} ms, {http_send.size_of(len(answer.body))}: {look.sent.method} {answer.address}"
    return f"{said}{_SCRIPT}" if look.script else said


def _headers_of(answer: http_send.Answer) -> str:
    return "\n".join([f"{answer.status} {answer.reason}".strip(), *(f"{name}: {value}" for name, value in answer.headers)])


def _as_sent(sent: http_send.Sent | None) -> str:
    """The request as it went, with what proves who asks hidden."""
    if sent is None:
        return ""
    lines = [f"{sent.method} {http_send.address_of(sent)}", *(f"{name}: {('(hidden)' if name.lower() in _HIDDEN else value)}" for name, value in sent.headers)]
    return "\n".join([*lines, "", _body_of(sent.body)]) if sent.body else "\n".join(lines)


def _body_of(body: bytes) -> str:
    """Its letters, or its size alone when it is not a text."""
    return f"{http_send.size_of(len(body))} of bytes" if b"\0" in body else body.decode("utf-8", errors="replace")
