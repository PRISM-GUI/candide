"""Bytes as programmers read them: the address, sixteen bytes in hexadecimal, and the text they make. Pure."""

from __future__ import annotations

from collections.abc import Iterator

IN_A_LINE = 16


def hex_dump(address: int, data: bytes) -> list[str]:
    digits = max(8, len(f"{address + len(data):x}"))
    return [f"{address + at:0{digits}x}  {_hexadecimal(line):<{_WIDTH}}  {_text(line)}" for at, line in _lines(data)]


def _lines(data: bytes) -> Iterator[tuple[int, bytes]]:
    return ((at, data[at : at + IN_A_LINE]) for at in range(0, len(data), IN_A_LINE))


def _hexadecimal(line: bytes) -> str:
    return "  ".join(line[at : at + 8].hex(" ") for at in range(0, len(line), 8))


_WIDTH = len(_hexadecimal(bytes(IN_A_LINE)))


def _text(line: bytes) -> str:
    return "".join(chr(byte) if 32 <= byte < 127 else "." for byte in line)


def differences(before: bytes, now: bytes, address: int) -> list[tuple[int, int, int]]:
    """(line, begin, end) in the dump of `now`, for each byte that is not as it was."""
    start = len(hex_dump(address, now)[0].partition(" ")[0]) + 2 if now else 0
    places = []
    for at, (old, new) in enumerate(zip(before, now)):
        if old != new:
            line, column = divmod(at, IN_A_LINE)
            begin = start + column * 3 + (column >= 8)
            places.append((line, begin, begin + 2))
    return places
