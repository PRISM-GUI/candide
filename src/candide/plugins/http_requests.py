"""Requests kept in an `.http` file, sent when the user asks for one, and the answer of each beside it. Nothing goes out
by itself: a click, the menu item, or an agent's command that the user approved."""

from __future__ import annotations

import contextvars
import json
import os
import pathlib
import posixpath
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass
from typing import NamedTuple

from candide.core import files, http_file, http_send
from candide.core.commands import CALLER
from candide.core.core import Core
from candide.core.files import project_text
from candide.core.workspace import names_a_project_file

_PUBLIC = "http-client.env.json"
_PRIVATE = "http-client.private.env.json"
ENVIRONMENTS = (_PUBLIC, _PRIVATE)
_MOST_FILE = http_file.MOST_BYTES
_MOST_BODY = 32_000_000  # bytes of the file a body may come from
_MOST_SAID = 100_000  # letters of an answer that an agent is told
_HIDDEN = ("set-cookie", "authorization")  # what it tells of the user, which an agent has no business with
_REFUSED = "the request, or what it is filled with, is not the one the user was asked about: ask again"
# What the user was asked about, of the call that asks and then sends: another one, of the same request, has its own.
_APPROVED: contextvars.ContextVar["Whole | None"] = contextvars.ContextVar("approved request", default=None)
_NOT_FILLED = f"a value of {_PRIVATE} asks for another one, which cannot be filled in"
_MARK = "\ue000"  # of a private use, as Unicode says
_CUT = "\u2026 cut"


@dataclass(frozen=True)
class Reading:
    """A file as the window needs it: the requests it holds, what it may be sent with, and what is wrong in it."""

    requests: tuple[http_file.Request, ...]
    environments: tuple[str, ...]
    trouble: str  # said of a file of environments that cannot be read; "" when all is well


class Whole(NamedTuple):
    """All that makes what is sent, before `{{$uuid}}` and the others, which differ each time."""

    request: http_file.Request
    values: dict[str, str]
    marked: dict[str, str]  # the same, a mark instead of each private value: where one goes, however it gets there
    secret: tuple[str, ...]  # the name each mark stands for
    file: bytes

    def sent(self, values: dict[str, str] | None = None) -> http_send.Sent:
        values, request = self.values if values is None else values, self.request
        headers = tuple((name, http_file.filled(value, values)) for name, value in request.headers)
        written = self.file.decode("utf-8", errors="replace") if request.fills_file else request.body
        body = self.file if request.body_file and not request.fills_file else http_file.filled(written, values).encode("utf-8")
        return http_send.Sent(request.method, http_file.filled(request.address, values), headers, body)

    def sent_or_silent(self) -> http_send.Sent:
        """Its error holds no value."""
        try:
            return self.sent()
        except http_file.HttpError:
            raise http_file.HttpError(_NOT_FILLED) from None

    def secrets_in(self, marked: http_send.Sent) -> list[str]:
        written = "\n".join((marked.address, *(value for _name, value in marked.headers), marked.body.decode("utf-8", errors="replace")))
        return sorted(name for at, name in enumerate(self.secret) if f"{_MARK}{at}{_MARK}" in written)

    def unmarked(self, text: str) -> str:
        for at, name in enumerate(self.secret):
            text = text.replace(f"{_MARK}{at}{_MARK}", "{{" + name + "}}")
        return text


class HttpPlugin:
    """Held by the core, `core.http`. The text of a file is read again each time: the editor's is what counts."""

    def __init__(self, core: Core):
        self._core = core
        core.commands.command("http.requests")(self.requests)
        core.commands.command("http.send", always_asks=True, shows=self._asked)(self.send)

    def requests(self, path: str) -> list[dict]:
        """The requests of an `.http` file, in order: the title, the method and the address of each, and the line it is at.
        No value of any environment is in them."""
        return [
            {"title": each.title, "method": each.method, "address": each.address, "line": each.line + 1}
            for each in http_file.requests_of(self.text(path))
        ]

    def send(self, path: str, line: int, environment: str = "") -> str:
        """Send the request at a line of an `.http` file, anywhere in it, and answer what came back: its status line, its
        headers and its body."""
        text, request = self._request(path, line)
        asked, by_agent = _APPROVED.get(), CALLER.get() is not None
        _APPROVED.set(None)
        whole = self._whole(path, text, request, environment)
        if by_agent and asked != whole:
            raise http_file.HttpError(_REFUSED)
        return said_of(http_send.Sending(whole.sent(), stays=by_agent).run(), request.has_script)

    def _asked(self, arguments: dict) -> dict:
        """What the user reads before an agent sends: where it goes and what goes along, which a path and a line do not tell."""
        _APPROVED.set(None)
        try:
            path, line, environment = str(arguments["path"]), int(arguments["line"]), str(arguments.get("environment", ""))
            text, request = self._request(path, line)
            whole = self._whole(path, text, request, environment)
            whole.sent(whole.marked)
            sent = whole.sent_or_silent()
            said = {**arguments, "sends": f"{sent.method} {_where(whole, sent)}", "along": _along(whole, sent)}
        except (KeyError, TypeError, ValueError) as error:
            return {**arguments, "sends": f"nothing: {error}"}
        _APPROVED.set(whole)
        return said

    def _request(self, path: str, line: int) -> tuple[str, http_file.Request]:
        text = self.text(path)
        request = http_file.request_at(http_file.requests_of(text), line - 1)
        if request is None:
            raise http_file.HttpError(f"there is no request at line {line}")
        return text, request

    def _whole(self, path: str, text: str, request: http_file.Request, environment: str) -> Whole:
        folder, public, private = self._environment_files(path)
        known = http_file.environments_of(public or "", private or "")
        if environment and environment not in known:
            raise http_file.HttpError(f"no environment is named {environment}: there is {', '.join(known) or 'none'}")
        secret = tuple(http_file.environments_of("", private or "").get(environment, {}))
        values = known.get(environment, {})
        marked = {**values, **{name: f"{_MARK}{at}{_MARK}" for at, name in enumerate(secret)}}
        file = self._body_file(path, request) if request.body_file else b""
        marks = http_file.variables_of(text, marked)  # first: what is wrong with these is said without a private value
        try:
            return Whole(request, http_file.variables_of(text, values), marks, secret, file)
        except http_file.HttpError:
            raise http_file.HttpError(_NOT_FILLED) from None

    def read(self, path: str, text: str) -> Reading:
        """What the window needs of a file, as its editor has it."""
        environments, trouble = self._environments(path)
        return Reading(tuple(http_file.requests_of(text)), tuple(environments), trouble)

    def environments(self, path: str) -> list[str]:
        """Those the file may be sent with, from its folder or the nearest above it in the project."""
        return list(self._environments(path)[0])

    def sending(self, path: str, text: str, request: http_file.Request, environment: str = "") -> http_send.Sending:
        """It on its way, every value filled and the body's file read."""
        return http_send.Sending(self._whole(path, text, request, environment).sent())

    def text(self, path: str) -> str:
        """Its text as the editor has it, else the disk's: an `HttpError` when the project has no such file."""
        root = self._core.workspace.root
        if not names_a_project_file(path) or not files.is_own_file(root, path):
            raise http_file.HttpError(f"{path} is not a file of the project")
        found = project_text(root, self._core.documents.texts(), path)
        if found is None:
            raise http_file.HttpError(f"{path} cannot be read")
        return found[:_MOST_FILE]

    def _environments(self, path: str) -> tuple[dict[str, dict[str, str]], str]:
        """Those of the folder of the file, else of the nearest above it in the project, and what is said of a file there
        that is not JSON."""
        folder, public, private = self._environment_files(path)
        trouble = _not_json(folder, _PUBLIC, public) or _not_json(folder, _PRIVATE, private)
        return http_file.environments_of(public or "", private or ""), trouble

    def _environment_files(self, path: str) -> tuple[str, str | None, str | None]:
        for folder in _folders_above(path):
            public, private = self._text_in(folder, _PUBLIC), self._text_in(folder, _PRIVATE)
            if public is not None or private is not None:
                return folder, public, private
        return "", None, None

    def _text_in(self, folder: str, name: str) -> str | None:
        """What that file of that folder holds, or None: it is not there, it is not the project's, or it cannot be read."""
        root, path = self._core.workspace.root, _joined(folder, name)
        if not files.is_own_file(root, path):
            return None
        try:
            return files.read_regular(root / path, _MOST_FILE, allow_symlink=False).decode("utf-8", errors="replace")
        except OSError:
            return None

    def _body_file(self, path: str, request: http_file.Request) -> bytes:
        """The bytes of the file the body names: it is relative to the `.http` file, and must be one of the project's."""
        root = self._core.workspace.root
        target = posixpath.normpath(_joined(posixpath.dirname(path), request.body_file))
        if not names_a_project_file(target) or not files.is_own_file(root, target):
            raise http_file.HttpError(f"{request.body_file} is not a file of the project")
        if _is_private(root / target):
            raise http_file.HttpError(f"{_PRIVATE} holds secrets: it is not sent")
        try:
            return files.read_regular(root / target, _MOST_BODY, allow_symlink=False)
        except OSError as error:
            raise http_file.HttpError(f"{request.body_file} cannot be read: {error}") from error


def _is_private(file: pathlib.Path) -> bool:
    """Also by the other names Windows has for it: in capitals, with a dot or a stream after it, or cut to eight letters."""
    if pathlib.PureWindowsPath(file.name.partition(":")[0]).name.rstrip(". ").lower() == _PRIVATE:
        return True
    try:
        return os.path.samefile(file, file.with_name(_PRIVATE))
    except OSError:
        return False


def _where(whole: Whole, sent: http_send.Sent) -> str:
    """The server as it is, the rest without a private value: the conversation is kept."""
    written = whole.sent(whole.marked)
    marked = whole.unmarked(http_send.whole_address(written).partition("?")[0])
    if "://" not in written.address:
        marked = marked.removeprefix("http://")  # added to it: a private value may already begin so
    try:
        address = http_send.address_of(sent).partition("?")[0]
        parts = urllib.parse.urlsplit(address)
    except ValueError:
        parts = urllib.parse.SplitResult("", "", "", "", "")
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise http_file.HttpError(f"{http_send.shown_address(marked)} is not an address of the web")
    if not any("{{" + name + "}}" in marked for name in whole.secret):
        return address
    return f"{parts.scheme}://{parts.netloc}, as {http_send.shown_address(marked)}"


def _along(whole: Whole, sent: http_send.Sent) -> str:
    """No value: the conversation is kept."""
    marked, size, file = whole.sent(whole.marked), http_send.size_of(len(sent.body)), whole.request.body_file
    said = (
        "a query" if "?" in sent.address else "",
        f"the headers {', '.join(name for name, _value in sent.headers)}" if sent.headers else "",
        f"{file}, {size}" if file else f"a body of {size}" if sent.body else "",
        f"{', '.join(used)} of {_PRIVATE}" if (used := whole.secrets_in(marked)) else "",
    )
    return "; ".join(filter(None, said)) or "nothing"


def said_of(answer: http_send.Answer, has_script: bool = False) -> str:
    """Its status line, its headers and its body, in one text: what sets a cookie and what proves who asked are hidden from
    an agent, the text stops at `_MOST_SAID` letters, and a script the request had is said not to have run."""
    text, _language = http_send.shown_body(answer)
    first = f"{answer.status} {answer.reason}".strip() + (", its script was not run" if has_script else "")
    lines = [first, *(f"{name}: {'(hidden)' if name.lower() in _HIDDEN else value}" for name, value in answer.headers)]
    whole = "\n".join([*lines, "", text]) if text else "\n".join(lines)
    return whole if len(whole) <= _MOST_SAID else f"{whole[:_MOST_SAID]}\n{_CUT}"


def _folders_above(path: str) -> Iterator[str]:
    """The folder of the file, then each above it in the project, the project's own last."""
    folder = posixpath.dirname(path)
    while True:
        yield folder
        if not folder:
            return
        folder = posixpath.dirname(folder)


def _joined(folder: str, name: str) -> str:
    return posixpath.join(folder, name) if folder else name


def _not_json(folder: str, name: str, text: str | None) -> str:
    """What is said of a file of environments that is not JSON; "" when it is one, or is not there."""
    if text is None or _is_json(text):
        return ""
    return f"{_joined(folder, name)} is not JSON: no environment is read there"


def _is_json(text: str) -> bool:
    try:
        json.loads(text)
    except (ValueError, RecursionError):
        return False
    return True


def activate(core: Core) -> None:
    core.http = HttpPlugin(core)
