"""A request of an `.http` file on its way over the web, and the answer read as the editor shows it: the bytes it holds,
and the text they make."""

from __future__ import annotations

import base64
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import zlib
from dataclasses import dataclass

from candide.core.http_file import HttpError

MOST_ANSWER = 20_000_000  # bytes of an answer that are read, and as many once it is unfolded
MOST_SHOWN = 2_000_000  # letters of it that the editor shows
MOST_REDIRECTS = 10
REDIRECTS = (301, 302, 303, 307, 308)
_CONNECT = 10.0  # seconds to reach the server
_QUIET = 60.0  # seconds without a byte before it is given up
_AGENT = "Candide"
# What may go on to another computer or port than the one asked: any other header may prove who asks (X-Api-Key).
_HARMLESS = ("accept", "accept-language", "accept-encoding", "user-agent", "content-type")
_OURS = ("content-length", "transfer-encoding")  # said from the bytes themselves
_FOLDINGS = ("gzip", "deflate")  # what an answer may be packed with: one that names others would come back unreadable
_JSON_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|[\[\]{},:]|[^\s\[\]{},:"]+')
_DEEPEST = 60  # levels of JSON that are set further in
_OTHERS = ("image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/x-icon", "audio/", "video/", "font/", "application/zip", "application/octet-stream", "application/pdf", "application/gzip", "application/x-tar")
_LANGUAGES = {"json": "json", "html": "html", "xml": "xml", "css": "css", "javascript": "javascript", "markdown": "markdown"}
_HEX = frozenset("0123456789abcdefABCDEF")


@dataclass(frozen=True)
class Sent:
    """What to send, as the file has it once its values are filled."""

    method: str
    address: str
    headers: tuple[tuple[str, str], ...] = ()
    body: bytes = b""


@dataclass(frozen=True)
class Answer:
    """What came back, and the address it came from last."""

    status: int
    reason: str
    headers: tuple[tuple[str, str], ...]
    body: bytes
    seconds: float
    address: str
    cut: bool  # there was more than `MOST_ANSWER`


class Sending:
    """One request on its way: on a thread of its own, stopped from another."""

    def __init__(self, sent: Sent, stays: bool = False):
        """`stays`: a redirect to another server is the answer, not followed."""
        self._sent, self._stays = sent, stays
        self._lock = threading.Lock()
        self._stopped = False
        self._connection: http.client.HTTPConnection | None = None

    @property
    def sent(self) -> Sent:
        """What goes out, with every value filled: what the window shows as it went."""
        return self._sent

    def run(self) -> Answer:
        started = time.monotonic()
        sent, address = self._sent, whole_address(self._sent)
        for hop in range(MOST_REDIRECTS + 1):
            parts = _split(address)
            status, reason, headers, body, cut, more = self._once(parts, sent)
            following = _after(sent, parts, address, more, status) if more is not None else None
            if following is None or self._ends_here(parts, *following):
                return Answer(status, reason, headers, body, time.monotonic() - started, without_password(address), cut)
            if hop == MOST_REDIRECTS:
                break
            sent, address = following
        raise HttpError(f"{_server(_split(address))} sends it on by more than {MOST_REDIRECTS} redirects")

    def _ends_here(self, parts: urllib.parse.SplitResult, sent: Sent, address: str) -> bool:
        """A body was written for the server that is asked, not for one it names."""
        return (self._stays or bool(sent.body)) and _is_elsewhere(parts, urllib.parse.urlsplit(address))

    def stop(self) -> None:
        """Another thread: the socket is shut down and `run` raises HttpError("stopped")."""
        with self._lock:
            self._stopped = True
            connection = self._connection
        _shut(connection)

    def _once(self, parts, sent: Sent) -> tuple[int, str, tuple[tuple[str, str], ...], bytes, bool, str | None]:
        connection = None
        try:
            connection = self._connect(parts)
            self._keep(connection)
            connection.connect()
            self._keep(connection)  # stopped while it connected: nothing is sent
            connection.sock.settimeout(_QUIET)
            _write(connection, sent, parts)
            answer = connection.getresponse()
            data = answer.read(MOST_ANSWER + 1)
            cut = len(data) > MOST_ANSWER
            headers = tuple(answer.headers.items())
            if (kind := answer.getheader("Content-Encoding", "")) and kind.strip().lower() in ("gzip", "deflate"):
                data, undone = _undone(data[:MOST_ANSWER], kind)
                cut = cut or undone
            more = answer.getheader("Location") if answer.status in REDIRECTS else None
            return answer.status, answer.reason, headers, data[:MOST_ANSWER], cut, more
        except HttpError:
            raise
        except ValueError as error:  # its words may be what proves who asks: they are not said again
            raise HttpError("stopped" if self._stopped else "a header, or the address, holds a letter that cannot be sent there (a new line?)") from error
        except (OSError, http.client.HTTPException) as error:
            raise HttpError("stopped" if self._stopped else f"{_server(parts)} does not answer: {error}") from error
        finally:
            self._forget(connection)

    def _connect(self, parts: urllib.parse.SplitResult) -> http.client.HTTPConnection:
        if parts.scheme == "http":
            return http.client.HTTPConnection(parts.hostname, parts.port, timeout=_CONNECT)
        return http.client.HTTPSConnection(parts.hostname, parts.port, timeout=_CONNECT, context=ssl.create_default_context())

    def _keep(self, connection: http.client.HTTPConnection) -> None:
        with self._lock:
            self._connection, stopped = connection, self._stopped
        if stopped:
            raise HttpError("stopped")

    def _forget(self, connection: http.client.HTTPConnection | None) -> None:
        with self._lock:
            self._connection = None
        if connection is not None:
            connection.close()


def shown_body(answer: Answer) -> tuple[str, str]:
    """What the editor shows of it, and the language of that text: JSON written again with an indent of two, a picture or
    another kind of bytes said by its size, and a text longer than `MOST_SHOWN` cut, its last line saying so."""
    kind = _kind_of(answer.headers)
    if _other_than_text(answer.body, kind):
        return f"{size_of(len(answer.body))} of {kind or 'bytes'}", ""
    text = _decoded(answer.body, answer.headers)
    if not answer.cut and len(text) <= MOST_SHOWN and (written := _as_json(text)):
        return written, "json"
    if answer.cut or len(text) > MOST_SHOWN:
        return f"{text[:MOST_SHOWN]}\n\u2026 cut", _language_of(kind)
    return text, _language_of(kind)


def size_of(count: int) -> str:
    """`12 bytes`, `1.2 KB` or `1.2 MB`, as one reads it in the answer's line."""
    if count < 1000:
        return f"{count} bytes"
    return f"{count / 1_000_000:.1f} MB" if count >= 1_000_000 else f"{count / 1000:.1f} KB"


def whole_address(sent: Sent) -> str:
    """An address without a scheme is asked as plain http, as a browser would; one that is only a path goes to the `Host` of its headers."""
    host = next((value for name, value in sent.headers if name.lower() == "host"), "")
    address = f"{host}{sent.address}" if sent.address.startswith("/") else sent.address
    return address if "://" in address else f"http://{address}"


def address_of(sent: Sent) -> str:
    """Where it goes, as one shows it."""
    return without_password(whole_address(sent))


def shown_address(address: str) -> str:
    """One that cannot be read may still hold a password."""
    scheme, there, rest = address.partition("://")
    server, slash, path = rest.partition("/")
    return f"{scheme}{there}{server.rpartition('@')[2]}{slash}{path}" if there else address


def without_password(address: str) -> str:
    parts = urllib.parse.urlsplit(address)
    return address if "@" not in parts.netloc else urllib.parse.urlunsplit(parts._replace(netloc=parts.netloc.rpartition("@")[2]))


def _split(address: str) -> urllib.parse.SplitResult:
    try:
        parts = urllib.parse.urlsplit(address)
        known = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:  # a port that is no number, an open bracket
        known = False
    if not known:
        raise HttpError(f"{shown_address(address)} is not an address of the web: it begins with http:// or https:// and names a computer")
    return parts


def _server(parts: urllib.parse.SplitResult) -> str:
    """`example.org:8000`, without the name and password that may be before it."""
    return parts.netloc.rpartition("@")[2]


def _target(parts: urllib.parse.SplitResult) -> str:
    """Its path and its query, what is not ASCII and the spaces percent-encoded; what is encoded already stays."""
    query = f"?{parts.query}" if parts.query else ""
    return _encoded(f"{parts.path or '/'}{query}")


def _encoded(text: str) -> str:
    """Every space and every letter that is not ASCII written as its bytes, and what is written that way already kept."""
    kept: list[str] = []
    at = 0
    while at < len(text):
        letter = text[at]
        written = text[at + 1 : at + 3]
        if letter == "%" and len(written) == 2 and all(digit in _HEX for digit in written):
            kept.append(text[at : at + 3])
            at += 3
            continue
        kept.append(letter if " " < letter <= "~" else urllib.parse.quote(letter, safe=""))
        at += 1
    return "".join(kept)


def _write(connection: http.client.HTTPConnection, sent: Sent, parts: urllib.parse.SplitResult) -> None:
    """Not by `HTTPConnection.request`, which sends a header written twice only once."""
    headers = _headers(sent, parts)
    connection.putrequest(sent.method, _target(parts), skip_host=any(name.lower() == "host" for name, _value in headers), skip_accept_encoding=True)
    for name, value in headers:
        connection.putheader(name, value.encode("utf-8"))
    connection.endheaders(sent.body or None)


def _headers(sent: Sent, parts: urllib.parse.SplitResult) -> list[tuple[str, str]]:
    """Those of the file, and those that Candide adds: who asks, the length, the name and password of the address."""
    kept = [(name, _as_understood(name.lower(), value)) for name, value in sent.headers if name.lower() not in _OURS]
    added = [("User-Agent", _AGENT), ("Accept", "*/*")]
    if sent.body or sent.method in ("POST", "PUT", "PATCH"):
        added.append(("Content-Length", str(len(sent.body))))
    if parts.username is not None:
        added.append(("Authorization", _basic(f"{urllib.parse.unquote(parts.username)}:{urllib.parse.unquote(parts.password or '')}")))
    named = {name.lower() for name, _value in kept}
    return [*kept, *((name, value) for name, value in added if name.lower() not in named)]


def _as_understood(name: str, value: str) -> str:
    """`Basic user password` and `Basic user:password` are written in clear in such a file, and sent encoded."""
    if name == "accept-encoding":
        return ", ".join(way for way in _FOLDINGS if way in value.lower()) or "identity"
    way, _, proof = value.partition(" ")
    if name != "authorization" or way.lower() != "basic":
        return value
    user, space, password = proof.strip().partition(" ")
    if space:
        return _basic(f"{user}:{password.strip()}")
    return _basic(user) if ":" in user else value


def _basic(proof: str) -> str:
    return f"Basic {base64.b64encode(proof.encode('utf-8')).decode('ascii')}"


def _is_elsewhere(one: urllib.parse.SplitResult, other: urllib.parse.SplitResult) -> bool:
    return (one.scheme, _server(one).lower()) != (other.scheme, _server(other).lower())


def _after(sent: Sent, parts: urllib.parse.SplitResult, here: str, more: str, status: int) -> tuple[Sent, str]:
    """What goes on to the address the answer names: a POST's 301, 302 and 303 become a GET without a body, and what proves
    who asks is not sent to another scheme, computer or port."""
    address = urllib.parse.urljoin(here, more).split("#")[0]
    following = urllib.parse.urlsplit(address)
    elsewhere = _is_elsewhere(parts, following)
    if not elsewhere and parts.username is not None and following.username is None:
        address = urllib.parse.urlunsplit(following._replace(netloc=parts.netloc))
    plain = status in (301, 302, 303) and sent.method not in ("GET", "HEAD")
    headers = tuple(
        (name, value)
        for name, value in sent.headers
        if not (elsewhere and name.lower() not in _HARMLESS) and not (plain and name.lower().startswith("content-"))
    )
    return Sent("GET" if plain else sent.method, address, headers, b"" if plain else sent.body), address


def _undone(data: bytes, encoding: str) -> tuple[bytes, bool]:
    """What it holds once unfolded, within `MOST_ANSWER`, and whether there was more."""
    ways = (16 + zlib.MAX_WBITS,) if encoding.strip().lower() == "gzip" else (zlib.MAX_WBITS, -zlib.MAX_WBITS)
    failed: Exception | None = None
    for bits in ways:
        try:
            machine = zlib.decompressobj(bits)
            out = machine.decompress(data, MOST_ANSWER + 1)
        except zlib.error as error:
            failed = error
            continue
        return out[:MOST_ANSWER], len(out) > MOST_ANSWER or bool(machine.unconsumed_tail)
    raise HttpError(f"its answer says it is {encoding}, and is not: {failed}")


def _shut(connection: http.client.HTTPConnection | None) -> None:
    if connection is not None and connection.sock is not None:
        try:
            connection.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # it ended by itself


def _kind_of(headers: tuple[tuple[str, str], ...]) -> str:
    return next((value.split(";")[0].strip().lower() for name, value in headers if name.lower() == "content-type"), "")


def _charset_of(headers: tuple[tuple[str, str], ...]) -> str:
    kind = next((value for name, value in headers if name.lower() == "content-type"), "")
    for part in kind.split(";")[1:]:
        name, _, value = part.partition("=")
        if name.strip().lower() == "charset":
            return value.strip().strip('"')
    return ""


def _other_than_text(body: bytes, kind: str) -> bool:
    return kind.startswith(_OTHERS) or b"\0" in body


def _decoded(body: bytes, headers: tuple[tuple[str, str], ...]) -> str:
    """Its letters, in the charset of its type, else UTF-8; what cannot be read is replaced."""
    try:
        return body.decode(_charset_of(headers) or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _as_json(text: str) -> str:
    """It written again with an indent of two, or "" when it is not JSON. Its own words are kept as they came: read and written, 1.10
    would become 1.1, and a name given twice would be there once."""
    if text.strip()[:1] not in ("{", "["):
        return ""
    try:
        json.loads(text)
    except (ValueError, RecursionError):
        return ""
    return _set_in(_JSON_WORD.findall(text))


def _set_in(words: list[str]) -> str:
    """"" when it would be longer than the editor shows."""
    written, depth, length = [], 0, 0
    for at, word in enumerate(words):
        before = words[at - 1] if at else ""
        depth -= word in ("}", "]")
        fresh = before == "," or before in ("{", "[") and word not in ("}", "]") or word in ("}", "]") and before not in ("{", "[")
        space = "\n" + "  " * min(depth, _DEEPEST) if fresh else " " if before == ":" else ""
        depth += word in ("{", "[")
        written.append(space + word)
        length += len(written[-1])
        if length > MOST_SHOWN:
            return ""
    return "".join(written)


def _language_of(kind: str) -> str:
    subtype = kind.partition("/")[2]
    if subtype in _LANGUAGES:
        return _LANGUAGES[subtype]
    return "json" if subtype.endswith("+json") else "xml" if subtype.endswith("+xml") else ""
