"""What a model would write next at the caret: asked from a server the user names (llama.cpp's, Ollama's, vLLM's or another that
speaks as OpenAI's), and no other. The model must be one that fills in the middle of a text, as those made for code do."""

from __future__ import annotations

import fnmatch
import http.client
import json
import os
import pathlib
import re
import ssl
import threading
import urllib.parse
from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass

_BEFORE, _AFTER = 8000, 2000  # letters sent, around the caret
_MOST_TOKENS = 128
_MOST_LINES = 12
_LONGEST_ANSWER = 1_000_000
_CONNECT_TIMEOUT, _TIMEOUT = 3, 15
# Of files that hold passwords and keys, nothing is sent.
_PRIVATE = (
    ".env*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.ppk", "*.jks", "*.keystore", "*.kdbx", "*.tfvars", "*.tfstate", "*.token", "*token.txt", "*token.json",
    "*tokens.txt", "*tokens.json", "id_*", "*secret*", "*credential*", "*passw*", ".htpasswd", ".pgpass", ".netrc", ".pypirc", ".npmrc", ".git-credentials", "kubeconfig*",
)
_PRIVATE_FOLDERS = frozenset({".ssh", ".aws", ".azure", ".gnupg", ".kube", ".docker", ".secrets", "secrets", ".credentials", "credentials", "private_keys"})
# How each family of models has the text before and after the hole.
_HOLES = (
    (("qwen", "codegemma"), "<|fim_prefix|>{before}<|fim_suffix|>{after}<|fim_middle|>"),
    (("starcoder", "stable-code", "granite"), "<fim_prefix>{before}<fim_suffix>{after}<fim_middle>"),
    (("deepseek",), "<｜fim▁begin｜>{before}<｜fim▁hole｜>{after}<｜fim▁end｜>"),
    (("codellama",), "<PRE> {before} <SUF>{after} <MID>"),
)
_MARKER = re.compile(r"<\|[^|<>\n]*\|>|<｜[^｜\n]*｜>|</?s>|<fim_\w+>|<EOT>|<(?:PRE|SUF|MID)>|<file_sep>")
_NOT_TEXT = re.compile("[^\t\n -~\u00a1-\u1fff\u2010-\u2027\u2030-\u205e\u2070-\ud7ff\uf900-\ufdff\ufe30-\ufefe\uff01-\uffef\U00010000-\U0003ffff]")
_ONLY_CLOSES = re.compile(r"""[\s)\]}>"'`,;:]*""")


class NoAnswer(Exception):
    """Why, in words for the user."""


@dataclass(frozen=True)
class Server:
    url: str  # http://localhost:8080/v1
    model: str = ""  # "": the first it has
    key_variable: str = ""  # the environment variable that holds its key
    certificate: str = ""  # of an authority the system does not know

    @classmethod
    def of(cls, settings: Mapping[str, str]) -> Server | None:
        """None: the user named none."""
        url = settings.get("url", "").strip().rstrip("/")
        return cls(url, *(settings.get(name, "").strip() for name in ("model", "key_variable", "certificate"))) if url else None

    @property
    def root(self) -> str:
        return self.url.removesuffix("/v1")


@dataclass(frozen=True)
class Place:
    before: str
    after: str

    @classmethod
    def at(cls, text: str, line: int, byte: int) -> Place:
        lines = text.split("\n")
        here = lines[line].encode()
        before = "\n".join([*lines[:line], here[:byte].decode(errors="ignore")])
        after = "\n".join([here[byte:].decode(errors="ignore"), *lines[line + 1 :]])
        return cls(before[-_BEFORE:], after[:_AFTER])

    def under(self, above: str) -> Place:
        """`above`: the code that comes before, kept elsewhere."""
        return Place(f"{above.rstrip()}\n\n{self.before}"[-_BEFORE:], self.after) if above.strip() else self

    @property
    def is_open(self) -> bool:
        """What follows on the line is nothing, or only closes: a text put there does not cut one in two."""
        return bool(self.before.strip()) and _ONLY_CLOSES.fullmatch(self.after.split("\n", 1)[0]) is not None


def may_be_sent(root: pathlib.Path, path: str) -> bool:
    """By its name and the folders it is in, and by those of the file a link leads to."""
    return not _is_private(pathlib.PurePath(path)) and not _is_private((root / path).resolve())


def _is_private(path: pathlib.PurePath) -> bool:
    *folders, name = (part.lower() for part in path.parts)
    return not _PRIVATE_FOLDERS.isdisjoint(folders) or any(fnmatch.fnmatchcase(name, pattern) for pattern in _PRIVATE)


def tidy(answer: str, place: Place) -> str:
    """What of the answer goes on from the caret, "" for nothing: models go on into the next function, repeat what follows, and
    close what is closed already."""
    text = answer.replace("\r\n", "\n")
    for wrong in (_MARKER, _NOT_TEXT):
        if found := wrong.search(text):
            text = text[: found.start()]
    rest, _, below = place.after.partition("\n")
    first, *others = text.split("\n")
    if rest.strip():
        return _before_closing(first, rest.strip()[0]).rstrip()
    margin = _indent(place.before.rsplit("\n", 1)[-1])
    follows = next((line.rstrip() for line in below.split("\n") if line.strip()), None)
    kept = [first]
    for line in others[: _MOST_LINES - 1]:
        if line.strip() and (_indent(line) < margin or line.rstrip() == follows):
            break
        kept.append(line)
    text = "\n".join(kept).rstrip()
    return "" if text.strip() == (follows or "").strip() or _says_again(text, place.before) else text


def _says_again(text: str, before: str) -> bool:
    """Its first two lines are there already, one after the other."""
    lines = [line for line in text.split("\n") if line.strip()][:2]
    return len(lines) == 2 and "\n".join(lines) in re.sub(r"\n\s*\n", "\n", before)


def _before_closing(text: str, closing: str) -> str:
    """Up to the `closing` that is there already, after the caret."""
    opening = {")": "(", "]": "[", "}": "{", ">": "<"}.get(closing, "")
    open_ones = 0
    for at, letter in enumerate(text):
        if letter == closing and open_ones == 0:
            return text[:at]
        open_ones += (letter == opening) - (letter == closing)
    return text


def _indent(line: str) -> int:
    expanded = line.expandtabs(8)
    return len(expanded) - len(expanded.lstrip())


class Suggester:
    """The last question only: a newer one ends the one before, there too."""

    def __init__(self, environment: Mapping[str, str] = os.environ):
        self._environment = environment
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="candide-suggestions")
        self._lock = threading.Lock()
        self._asked = 0
        self._connection: http.client.HTTPConnection | None = None
        self._ways: dict[Server, tuple[str, str]] = {}  # how each server is asked, and the model's name

    def ask(self, server: Server, place: Place, may_send: Callable[[], bool] = lambda: True) -> Future:
        """The text to suggest, "" for none; NoAnswer when the server gives none. `may_send`, on another thread, says whether the text may
        leave this program."""
        with self._lock:
            self._asked += 1
            asked = self._asked
            self._end_question()
        return self._worker.submit(lambda: self._answer(asked, server, place) if may_send() else "")

    def forget(self) -> None:
        with self._lock:
            self._asked += 1
            self._end_question()

    def close(self) -> None:
        self.forget()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def _end_question(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None and connection.sock is not None:
            try:
                connection.sock.shutdown(2)
            except OSError:
                pass  # it ended by itself

    def _answer(self, asked: int, server: Server, place: Place) -> str:
        try:
            way, model = self._ways.get(server) or self._learn(asked, server)
            path, question, read = _question(way, model, place)
            return tidy(read(self._request(asked, server, path, question)), place) if asked == self._asked else ""
        except NoAnswer:
            if asked != self._asked:
                return ""
            self._ways.pop(server, None)  # another program may answer there the next time
            raise

    def _learn(self, asked: int, server: Server) -> tuple[str, str]:
        model = server.model or self._first_model(asked, server)
        hole = next((hole for names, hole in _HOLES if any(name in model.lower() for name in names)), "")
        way = "ollama" if self._has(asked, server, "/api/version") else "infill" if self._has(asked, server, "/props") else hole or "suffix"
        if asked != self._asked:  # the server was not heard to the end
            raise NoAnswer("Another question took its place")
        self._ways[server] = way, model
        return way, model

    def _first_model(self, asked: int, server: Server) -> str:
        listed = self._request(asked, server, f"{server.url}/models").get("data") or []
        first = listed[0] if isinstance(listed, list) and listed else None
        model = first.get("id") if isinstance(first, dict) else None
        if not model:
            raise NoAnswer(f"{server.url} has no model")
        return str(model)

    def _has(self, asked: int, server: Server, path: str) -> bool:
        try:
            return bool(self._request(asked, server, f"{server.root}{path}"))
        except NoAnswer:
            return False

    def _request(self, asked: int, server: Server, url: str, question: dict | None = None) -> dict:
        """No redirection is followed: the code goes to the address the user wrote."""
        url = url if "://" in url else (server.root if url == "/infill" else server.url) + url
        parts = urllib.parse.urlsplit(url)
        headers = {"Content-Type": "application/json", **self._key(server)}
        try:
            connection = _connect(parts, server.certificate)
            with self._lock:
                if asked != self._asked:
                    raise NoAnswer("Another question took its place")
                self._connection = connection
            try:
                connection.connect()
                connection.sock.settimeout(_TIMEOUT)
                connection.request("POST" if question else "GET", parts.path, json.dumps(question) if question else None, headers)
                answer = connection.getresponse()
                body = answer.read(_LONGEST_ANSWER)
            finally:
                connection.close()
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise NoAnswer(f"{parts.netloc or url} does not answer: {error}") from error
        if answer.status != 200:
            raise NoAnswer(f"{parts.netloc} answered {answer.status} {answer.reason}: {_said(body)}")
        try:
            found = json.loads(body)
        except ValueError as error:
            raise NoAnswer(f"{parts.netloc} did not answer as a model server does") from error
        return found if isinstance(found, dict) else {}

    def _key(self, server: Server) -> dict[str, str]:
        if not server.key_variable:
            return {}
        key = self._environment.get(server.key_variable, "")
        if not key:
            raise NoAnswer(f"The environment variable {server.key_variable} is not set")
        return {"Authorization": f"Bearer {key}"}


def _connect(parts: urllib.parse.SplitResult, certificate: str) -> http.client.HTTPConnection:
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("its address begins with http:// or https://")
    if parts.scheme == "http":
        return http.client.HTTPConnection(parts.hostname, parts.port, timeout=_CONNECT_TIMEOUT)
    context = ssl.create_default_context()
    if certificate:
        context.load_verify_locations(pathlib.Path(certificate).expanduser())
    return http.client.HTTPSConnection(parts.hostname, parts.port, timeout=_CONNECT_TIMEOUT, context=context)


def _question(way: str, model: str, place: Place) -> tuple[str, dict, Callable[[dict], str]]:
    """The path to ask, what, and how to read the answer."""
    if way == "infill":  # llama.cpp's own: it knows how its model has the hole
        asked = {"input_prefix": place.before, "input_suffix": place.after, "n_predict": _MOST_TOKENS, "temperature": 0, "model": model}
        return "/infill", asked, lambda answer: str(answer.get("content", ""))
    if way in ("suffix", "ollama"):
        hole = {"prompt": place.before, "suffix": place.after}
    else:
        begin, middle, end = re.split(r"\{before\}|\{after\}", way)
        hole = {"prompt": f"{begin}{place.before}{middle}{place.after}{end}"}
    return "/completions", {"model": model, **hole, "max_tokens": _MOST_TOKENS, "temperature": 0}, _first_choice


def _first_choice(answer: dict) -> str:
    choices = answer.get("choices")
    return str(choices[0].get("text") or "") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else ""


def _said(body: bytes) -> str:
    text = body[:2000].decode(errors="replace")
    try:
        error = json.loads(text).get("error", text)
        text = str(error.get("message", error) if isinstance(error, dict) else error)
    except (ValueError, AttributeError):
        pass
    return " ".join(text.split())[:200]
