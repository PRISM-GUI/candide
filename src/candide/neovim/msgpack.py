"""The part of MessagePack that Neovim speaks (https://github.com/msgpack/msgpack/blob/master/spec.md).

Its handles (buffer, window, tab page) are ext types 0 to 2, each around a packed integer. What is read is bounded: a
message is at most `MAX_BYTES` long and `MAX_DEPTH` deep."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import BinaryIO

MAX_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 32


class MsgpackError(ValueError):
    """Not a message Neovim would send, or one too large."""


@dataclass(frozen=True)
class Handle:
    kind: int  # 0 a buffer, 1 a window, 2 a tab page
    number: int


def pack(value, depth: int = 0) -> bytes:
    if depth > MAX_DEPTH:
        raise MsgpackError("nested too deeply")
    match value:
        case None:
            return b"\xc0"
        case bool():
            return b"\xc3" if value else b"\xc2"
        case int():
            return _pack_int(value)
        case float():
            return struct.pack(">Bd", 0xCB, value)
        case str():
            data = value.encode("utf-8", "replace")
            return _header(len(data), 0xA0, 31, (0xD9, 0xDA, 0xDB)) + data
        case bytes():
            return _header(len(value), None, -1, (0xC4, 0xC5, 0xC6)) + value
        case list() | tuple():
            packed = [pack(each, depth + 1) for each in value]
            return _header(len(value), 0x90, 15, (None, 0xDC, 0xDD)) + b"".join(packed)
        case dict():
            packed = [pack(each, depth + 1) for pair in value.items() for each in pair]
            return _header(len(value), 0x80, 15, (None, 0xDE, 0xDF)) + b"".join(packed)
        case Handle():
            data = _pack_int(value.number)
            return struct.pack(">BBB", 0xC7, len(data), value.kind) + data
    raise MsgpackError(f"cannot send a {type(value).__name__}")


def _pack_int(value: int) -> bytes:
    if -32 <= value < 128:
        return struct.pack(">b", value)
    try:
        return struct.pack(">Bq", 0xD3, value) if value < 2**63 else struct.pack(">BQ", 0xCF, value)
    except struct.error as error:
        raise MsgpackError(f"{value} is too large") from error


def _header(size: int, short: int | None, longest: int, codes: tuple[int | None, int, int]) -> bytes:
    """The short form up to `longest`, else the code of the smallest size field there is."""
    if short is not None and size <= longest:
        return bytes([short | size])
    for code, form, limit in zip(codes, (">BB", ">BH", ">BI"), (2**8, 2**16, 2**32)):
        if code is not None and size < limit:
            return struct.pack(form, code, size)
    raise MsgpackError("too long to send")


_NUMBERS = {
    0xCA: ">f", 0xCB: ">d", 0xCC: ">B", 0xCD: ">H", 0xCE: ">I", 0xCF: ">Q", 0xD0: ">b", 0xD1: ">h", 0xD2: ">i", 0xD3: ">q",
}
_SIZES = {1: ">B", 2: ">H", 4: ">I"}
_SIZED = {  # what follows a size of so many bytes
    0xC4: ("bytes", 1), 0xC5: ("bytes", 2), 0xC6: ("bytes", 4), 0xC7: ("ext", 1), 0xC8: ("ext", 2), 0xC9: ("ext", 4),
    0xD9: ("str", 1), 0xDA: ("str", 2), 0xDB: ("str", 4), 0xDC: ("list", 2), 0xDD: ("list", 4), 0xDE: ("dict", 2), 0xDF: ("dict", 4),
}
_CONSTANTS = {0xC0: None, 0xC2: False, 0xC3: True}


def read(stream: BinaryIO):
    """The next message of a stream whose `read(n)` waits for n bytes; EOFError when it ends."""
    return _Message(stream).value(0)


class _Message:
    def __init__(self, stream: BinaryIO):
        self._stream = stream
        self._left = MAX_BYTES

    def _bytes(self, size: int) -> bytes:
        self._left -= size
        if self._left < 0:
            raise MsgpackError("a message too large")
        data = self._stream.read(size)
        if len(data) < size:
            raise EOFError
        return data

    def _number(self, form: str):
        return struct.unpack(form, self._bytes(struct.calcsize(form)))[0]

    def value(self, depth: int):
        if depth > MAX_DEPTH:
            raise MsgpackError("nested too deeply")
        code = self._bytes(1)[0]
        if code < 0x80:
            return code
        if code >= 0xE0:
            return code - 0x100
        if code < 0x90:
            return self._sized("dict", code & 0x0F, depth)
        if code < 0xA0:
            return self._sized("list", code & 0x0F, depth)
        if code < 0xC0:
            return self._sized("str", code & 0x1F, depth)
        if code in _CONSTANTS:
            return _CONSTANTS[code]
        if code in _NUMBERS:
            return self._number(_NUMBERS[code])
        if 0xD4 <= code <= 0xD8:
            return self._sized("ext", 1 << (code - 0xD4), depth)
        if code in _SIZED:
            kind, width = _SIZED[code]
            return self._sized(kind, self._number(_SIZES[width]), depth)
        raise MsgpackError(f"unknown code {code:#x}")

    def _sized(self, kind: str, size: int, depth: int):
        if kind == "str":
            return self._bytes(size).decode("utf-8", "replace")
        if kind == "bytes":
            return self._bytes(size)
        if kind == "ext":
            return self._ext(size, depth)
        if size > self._left:  # each takes a byte at least: no list is made for a lie
            raise MsgpackError("a message too large")
        if kind == "list":
            return [self.value(depth + 1) for _ in range(size)]
        return self._dict(size, depth)

    def _dict(self, size: int, depth: int) -> dict:
        pairs = [(self.value(depth + 1), self.value(depth + 1)) for _ in range(size)]
        try:
            return dict(pairs)
        except TypeError as error:
            raise MsgpackError("a list or a map as a key") from error

    def _ext(self, size: int, depth: int):
        kind = self._number(">b")
        if kind not in (0, 1, 2):
            return self._bytes(size)
        number = self.value(depth + 1)
        if not isinstance(number, int):
            raise MsgpackError("a handle that is no number")
        return Handle(kind, number)
