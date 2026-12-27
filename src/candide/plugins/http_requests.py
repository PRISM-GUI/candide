"""Requests kept in an `.http` file, sent when the user asks for one, and the answer of each beside it. Nothing goes out
by itself: a click, the menu item, or an agent's command that the user approved."""

from __future__ import annotations

import contextvars
import json
import posixpath
from collections.abc import Iterator
from dataclasses import dataclass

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
_APPROVED: contextvars.ContextVar[tuple | None] = contextvars.ContextVar("approved request", default=None)
_CUT = "\u2026 cut"


@dataclass(frozen=True)
class Reading:
    """A file as the window needs it: the requests it holds, what it may be sent with, and what is wrong in it."""

    requests: tuple[http_file.Request, ...]
    environments: tuple[str, ...]
    trouble: str  # said of a file of environments that cannot be read; "" when all is well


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
        return said_of(http_send.Sending(self._sent(request, whole), stays=by_agent).run(), request.has_script)

    def _asked(self, arguments: dict) -> dict:
        """What the user reads before an agent sends: where it goes and what goes along, which a path and a line do not tell."""
        _APPROVED.set(None)
        try:
            path, line, environment = str(arguments["path"]), int(arguments["line"]), str(arguments.get("environment", ""))
            text, request = self._request(path, line)
            whole = self._whole(path, text, request, environment)
            sent = self._sent(request, whole)
        except (KeyError, TypeError, ValueError) as error:
            return {**arguments, "sends": f"nothing: {error}"}
        _APPROVED.set(whole)
        return {**arguments, "sends": f"{sent.method} {http_send.address_of(sent).partition('?')[0]}", "along": self._along(path, request, environment, sent)}

    def _along(self, path: str, request: http_file.Request, environment: str, sent: http_send.Sent) -> str:
        """No value: the conversation is kept."""
        private = http_file.environments_of("", self._environment_files(path)[2] or "").get(environment, {})
        written = "\n".join(self._written(path, request)).replace(" ", "")
        used = sorted(name for name in private if "{{" + name.replace(" ", "") + "}}" in written)
        said = (
            "a query" if "?" in sent.address else "",
            f"the headers {', '.join(name for name, _value in sent.headers)}" if sent.headers else "",
            f"{request.body_file}, {http_send.size_of(len(sent.body))}" if request.body_file else f"a body of {http_send.size_of(len(sent.body))}" if sent.body else "",
            f"{', '.join(used)} of {_PRIVATE}" if used else "",
        )
        return "; ".join(filter(None, said)) or "nothing"

    def _written(self, path: str, request: http_file.Request) -> list[str]:
        """Where a value may be asked for, those of the file too, which may lead to one of the environment."""
        body = self._body_file(path, request).decode("utf-8", errors="replace") if request.fills_file else request.body
        variables = [line for line in self.text(path).split("\n") if line.startswith("@")]
        return [request.address, body, *(value for _name, value in request.headers), *variables]

    def _request(self, path: str, line: int) -> tuple[str, http_file.Request]:
        text = self.text(path)
        request = http_file.request_at(http_file.requests_of(text), line - 1)
        if request is None:
            raise http_file.HttpError(f"there is no request at line {line}")
        return text, request

    def _whole(self, path: str, text: str, request: http_file.Request, environment: str) -> tuple:
        """All that makes it, before `{{$uuid}}` and the others, which differ each time."""
        values = self._values(path, text, environment)
        return request, values, self._body_file(path, request) if request.body_file else b""

    def read(self, path: str, text: str) -> Reading:
        """What the window needs of a file, as its editor has it."""
        environments, trouble = self._environments(path)
        return Reading(tuple(http_file.requests_of(text)), tuple(environments), trouble)

    def environments(self, path: str) -> list[str]:
        """Those the file may be sent with, from its folder or the nearest above it in the project."""
        return list(self._environments(path)[0])

    def sending(self, path: str, text: str, request: http_file.Request, environment: str = "") -> http_send.Sending:
        """It on its way, every value filled and the body's file read."""
        return http_send.Sending(self._sent(request, self._whole(path, text, request, environment)))

    def _sent(self, request: http_file.Request, whole: tuple) -> http_send.Sent:
        _request, values, file = whole
        headers = tuple((name, http_file.filled(value, values)) for name, value in request.headers)
        written = file.decode("utf-8", errors="replace") if request.fills_file else request.body
        body = file if request.body_file and not request.fills_file else http_file.filled(written, values).encode("utf-8")
        return http_send.Sent(request.method, http_file.filled(request.address, values), headers, body)

    def _values(self, path: str, text: str, environment: str) -> dict[str, str]:
        known = self._environments(path)[0]
        if environment and environment not in known:
            raise http_file.HttpError(f"no environment is named {environment}: there is {', '.join(known) or 'none'}")
        return {**known.get(environment, {}), **http_file.variables_of(text)}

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
        if posixpath.basename(target).lower() == _PRIVATE:
            raise http_file.HttpError(f"{_PRIVATE} holds secrets: it is not sent")
        if not names_a_project_file(target) or not files.is_own_file(root, target):
            raise http_file.HttpError(f"{request.body_file} is not a file of the project")
        try:
            return files.read_regular(root / target, _MOST_BODY, allow_symlink=False)
        except OSError as error:
            raise http_file.HttpError(f"{request.body_file} cannot be read: {error}") from error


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
