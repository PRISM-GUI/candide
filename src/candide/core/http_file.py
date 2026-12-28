"""An `.http` file read as requests: what JetBrains' HTTP Client and VS Code's REST Client keep there, and nothing else.
No disk, no network: a text is all it needs, and a hostile one stays cheap."""

from __future__ import annotations

import json
import random
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone

MOST_BYTES = 1_000_000  # of the text that is read, and of what filling its values may make
MOST_REQUESTS = 500
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
SEPARATOR = "###"  # a line that begins one, and the words after it name it
_LONGEST = 2000  # letters of a line that has colours
_OPEN, _CLOSE = "{{", "}}"
_SCRIPT = ("> {%", ">{%", "< {%", "<{%")  # JetBrains' scripts, before a request or after its body, up to "%}": they are not sent
_NOT_SENT = (">", ">>", ">>!", "<>")  # before the path of a script, or of a file for the answer
_NAME = "@name"


class HttpError(ValueError):
    """Why a request cannot be read or sent, as one plain line for the user."""


@dataclass(frozen=True)
class Request:
    """One request of a file: where it is, what it asks, and what it sends."""

    line: int  # 0-based, of the request line
    first: int  # 0-based, of the line its part begins at: its "###" line, else the request line
    title: str
    method: str
    address: str
    headers: tuple[tuple[str, str], ...] = ()
    body: str = ""
    body_file: str = ""  # a body written as one line "< path", or "<@ path"
    fills_file: bool = False  # whether the values are filled in that file too
    has_script: bool = False  # a script followed it, and was not kept


def requests_of(text: str) -> list[Request]:
    """Its requests, in the order they are written, at most `MOST_REQUESTS` of them."""
    found: list[Request] = []
    for start, chunk in _parts(text[:MOST_BYTES]):
        if (request := _request_of(chunk, start)) is not None:
            found.append(request)
            if len(found) == MOST_REQUESTS:
                break
    return found


def variables_of(text: str, known: dict[str, str] | None = None) -> dict[str, str]:
    """The `@name = value` lines above the request line of any part, each with the values written above it, and those `known`
    from elsewhere, already in it: added to these.
    One that grows past `MOST_BYTES` is an `HttpError`: filling it would never end."""
    found: dict[str, str] = dict(known or {})
    for _start, written in _parts(text[:MOST_BYTES]):
        chunk, _has_script = _without_scripts(written)
        for line in chunk[: _until_request(chunk)]:
            if (variable := _variable_of(line)) is not None:
                name, value = variable
                found[name] = value  # as written first, so that a value which leads to itself is named as such
                found[name] = _Filler(found).fill(value)
    return found


def environments_of(public: str, private: str) -> dict[str, dict[str, str]]:
    """What each file says, the private one winning name by name. A text that is not a JSON object of objects says nothing:
    whoever read it says so."""
    found: dict[str, dict[str, str]] = {}
    for text in (public, private):
        for name, values in _read_environments(text).items():
            found.setdefault(name, {}).update(values)
    return found


def filled(text: str, variables: dict[str, str]) -> str:
    """`text` with each `{{name}}` replaced by its value, of `variables` or of the ones only one place gives
    (`{{$uuid}}`, `{{$timestamp}}`…). An `HttpError` names a value nobody gives, a value that leads to itself, and
    filling that would make more than `MOST_BYTES`."""
    return _Filler(variables).fill(text)


def colours(text: str) -> list[tuple[int, int, int, str]]:
    """What each line holds: its number, where it begins and ends in bytes, and one of PRISM's styles."""
    found = []
    for start, written in _parts(text[:MOST_BYTES]):
        chunk, _has_script = _without_scripts(written)
        here, in_headers = _until_request(chunk), True
        for at, line in enumerate(chunk):
            in_headers = in_headers and (at <= here or bool(line.strip()))
            found += [(start + at, begin, end, style) for begin, end, style in _colours_of(line, at - here if in_headers else None) if begin < end]
    return found


def _colours_of(line: str, place: int | None) -> Iterator[tuple[int, int, str]]:
    """`place`: 0 for the request line, more for its headers, less above it, None in a body."""
    if len(line) > _LONGEST:
        return
    if place is not None and (line.startswith(SEPARATOR) or _is_comment(line)):
        yield 0, _width(line), "function" if line.startswith(SEPARATOR) else "comment"
        return
    if place is not None and place < 0 and _variable_of(line):
        yield 0, _width(line.partition("=")[0]), "property"
    elif place == 0 and line.split()[0].upper() in METHODS:
        yield 0, _width(line.split()[0]), "keyword"
    elif place is not None and place > 0 and not line[0].isspace():
        yield 0, _width(line.partition(":")[0]), "property"
    at = 0
    while (begin := line.find(_OPEN, at)) >= 0 and (end := line.find(_CLOSE, begin)) >= 0:
        at = end + len(_CLOSE)
        yield _width(line[:begin]), _width(line[:at]), "number"


def _width(text: str) -> int:
    return len(text.encode("utf-8"))


def request_at(requests: list[Request], line: int) -> Request | None:
    """The request whose part `line` (0-based) is in; None above the first of them."""
    found: Request | None = None
    for request in requests:
        if request.first > line:
            break
        found = request
    return found


def _parts(text: str) -> Iterator[tuple[int, list[str]]]:
    """Its parts, each with the index of its first line: one begins at every line starting with "###", and what is
    written before the first of them is a part too."""
    lines = text.replace("\r\n", "\n").split("\n")
    start = 0
    for at, line in enumerate(lines):
        if line.startswith(SEPARATOR) and at > start:
            yield start, lines[start:at]
            start = at
    yield start, lines[start:]


def _until_request(chunk: list[str]) -> int:
    """Where its request line is, or `len(chunk)`: what is above it is variables and comments, and nothing to send."""
    at = 0
    while at < len(chunk) and _is_above(chunk[at]):
        at += 1
    return at


def _is_above(line: str) -> bool:
    """A line that comes before the request one: empty, a comment, the "###" that begins the part, or a variable."""
    return not line.strip() or _is_comment(line) or line.startswith("@")


def _is_comment(line: str) -> bool:
    return line.startswith("#") or line.startswith("//")


def _variable_of(line: str) -> tuple[str, str] | None:
    """`@name = value`, or None for another line."""
    if not line.startswith("@") or "=" not in line:
        return None
    name, _, value = line[1:].partition("=")
    return (name.strip(), value.strip()) if name.strip() else None


def _name_of(line: str) -> str:
    """`# @name x` or `// @name x`, else "": what names a request that has no title."""
    if not _is_comment(line):
        return ""
    words = (line[2:] if line.startswith("//") else line[1:]).split()
    return words[1] if len(words) > 1 and words[0] == _NAME else ""


def _request_of(chunk: list[str], start: int) -> Request | None:
    chunk, has_script = _without_scripts(chunk)
    here = _until_request(chunk)
    if here == len(chunk):
        return None
    line = start + here
    method, address = _request_line(chunk[here])
    address, at = _continued(chunk, here + 1, address)
    headers, at = _headers(chunk, at)
    body, body_file, fills_file = _body(chunk[at:])
    named = next((name for name in map(_name_of, reversed(chunk[:here])) if name), "")
    title = _heading_of(chunk) or named or _title_of(method, address)
    return Request(line, start if chunk[0].startswith(SEPARATOR) else line, title, method, address, headers, body, body_file, fills_file, has_script)


def _without_scripts(chunk: list[str]) -> tuple[list[str], bool]:
    """Their lines left empty, so that the others keep their places, and whether there was one."""
    kept, inside, found = [], False, False
    for line in chunk:
        begins = not inside and line.startswith(_SCRIPT)
        dropped = inside or begins or _names_a_script(line)
        found = found or dropped
        inside = (inside or begins) and "%}" not in line
        kept.append("" if dropped else line)
    return kept, found


def _names_a_script(line: str) -> bool:
    words = line.split()
    return len(words) == 2 and words[0] in _NOT_SENT


def _heading_of(chunk: list[str]) -> str:
    """The words after the "###" that begins the part, or ""."""
    return chunk[0][len(SEPARATOR) :].strip() if chunk[0].startswith(SEPARATOR) else ""


def _request_line(line: str) -> tuple[str, str]:
    """The method, GET when nobody writes one, and the address without the version after it."""
    words = line.split()
    method = "GET"
    if words and words[0].upper() in METHODS:
        method = words.pop(0).upper()
    if len(words) > 1 and words[-1].startswith("HTTP/"):
        words.pop()
    return method, " ".join(words)


def _continued(chunk: list[str], at: int, address: str) -> tuple[str, int]:
    """The address goes on in each indented line that begins with "?" or "&"."""
    while at < len(chunk) and chunk[at][:1] in (" ", "\t") and chunk[at].strip()[:1] in ("?", "&"):
        address += chunk[at].strip()
        at += 1
    return address, at


def _headers(chunk: list[str], at: int) -> tuple[tuple[tuple[str, str], ...], int]:
    """Those up to the first empty line, and where the body begins."""
    headers: list[tuple[str, str]] = []
    while at < len(chunk):
        line = chunk[at]
        if not line.strip():
            return tuple(headers), at + 1
        if _is_comment(line):
            at += 1
            continue
        name, colon, value = line.partition(":")
        if not colon:
            return tuple(headers), at
        headers.append((name.strip(), value.strip()))
        at += 1
    return tuple(headers), at


def _body(lines: list[str]) -> tuple[str, str, bool]:
    """What it sends, the file it sends instead, and whether its values are filled there."""
    kept = list(lines)
    while kept and not kept[-1].strip():
        kept.pop()
    written = [line for line in kept if line.strip()]
    if len(written) == 1 and _names_a_file(written[0].strip()):
        target = written[0].strip()[1:].strip()
        fills = target.startswith("@")
        return "", target[1:].strip() if fills else target, fills
    return "\n".join(kept), "", False


def _names_a_file(line: str) -> bool:
    """A body that is the path of a file is "< path" or "<@ path": one that only begins with "<" is sent as it is."""
    return line.removeprefix("<").removeprefix("@")[:1] in (" ", "\t")


def _title_of(method: str, address: str) -> str:
    """The method and the address as written, without the variable the address may begin with: "GET /missions"."""
    shown = address
    if shown.startswith(_OPEN) and (end := shown.find(_CLOSE, len(_OPEN))) > 0:
        shown = shown[end + len(_CLOSE) :]
    return f"{method} {shown}".strip()


def _read_environments(text: str) -> dict[str, dict[str, str]]:
    try:
        found = json.loads(text) if text.strip() else {}
    except (ValueError, RecursionError):
        return {}
    if not isinstance(found, dict):
        return {}
    return {name: _text_values(values) for name, values in found.items() if isinstance(values, dict)}


def _text_values(values: dict) -> dict[str, str]:
    """Numbers and booleans become text; what is neither is left out."""
    kept: dict[str, str] = {}
    for name, value in values.items():
        if isinstance(value, bool):
            kept[str(name)] = "true" if value else "false"
        elif isinstance(value, (int, float)):
            kept[str(name)] = str(value)
        elif isinstance(value, str):
            kept[str(name)] = value
    return kept


@dataclass(frozen=True)
class _Piece:
    """A text still to read, and how far in it the filler is."""

    text: str
    at: int
    names: tuple[str, ...]  # the values being filled, from the outside: one that meets itself would never end


class _Filler:
    """Fills the values of one text, within `MOST_BYTES`: what is written literally counts, so a value that doubles
    another stops long before the memory would be gone."""

    def __init__(self, variables: dict[str, str]):
        self._variables = variables
        self._made = 0

    def fill(self, text: str) -> str:
        self._made = 0
        pieces: list[str] = []
        stack = [_Piece(text, 0, ())]
        while stack:
            piece = stack[-1]
            start = piece.text.find(_OPEN, piece.at)
            end = piece.text.find(_CLOSE, start + len(_OPEN)) if start >= 0 else -1
            if end < 0:
                self._keep(pieces, piece.text[piece.at :])
                stack.pop()
                continue
            self._keep(pieces, piece.text[piece.at : start])
            name = piece.text[start + len(_OPEN) : end].strip()
            stack[-1] = _Piece(piece.text, end + len(_CLOSE), piece.names)
            stack.append(_Piece(self._value_of(name, piece.names), 0, (*piece.names, name)))
        return "".join(pieces)

    def _value_of(self, name: str, names: tuple[str, ...]) -> str:
        if name in names:
            raise HttpError(f"`{name}` is defined by itself")
        if name.startswith("$"):
            return _given(name)
        if name in self._variables:
            return self._variables[name]
        raise HttpError(f"No value for {{{{{name}}}}}")

    def _keep(self, pieces: list[str], text: str) -> None:
        self._made += len(text.encode("utf-8"))
        if self._made > MOST_BYTES:
            raise HttpError(f"its values make more than {MOST_BYTES // 1_000_000} MB")
        pieces.append(text)


def _given(name: str) -> str:
    """The values only one place gives, as JetBrains writes them."""
    if name in ("$uuid", "$guid", "$random.uuid"):
        return str(uuid.uuid4())
    if name == "$timestamp":
        return str(int(time.time()))
    if name == "$isoTimestamp":
        now = datetime.now(timezone.utc)
        return f"{now.strftime('%Y-%m-%dT%H:%M:%S')}.{now.microsecond // 1000:03d}Z"
    if name == "$randomInt":
        return str(random.randint(0, 1000))
    raise HttpError(f"No value for {{{{{name}}}}}")
