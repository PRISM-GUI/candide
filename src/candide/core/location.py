from dataclasses import dataclass


@dataclass(frozen=True)
class Position:
    line: int
    character: int


@dataclass(frozen=True)
class Range:
    start: Position
    end: Position


@dataclass(frozen=True)
class Location:
    path: str
    range: Range


def utf16_to_byte(line_text: str, character: int) -> int:
    if line_text.isascii():
        return min(max(character, 0), len(line_text))
    byte = units = 0
    for char in line_text:
        if units >= character:
            break
        units += 2 if ord(char) > 0xFFFF else 1
        byte += len(char.encode())
    return byte


def byte_to_utf16(line_text: str, byte: int) -> int:
    consumed = units = 0
    for char in line_text:
        if consumed >= byte:
            break
        consumed += len(char.encode())
        units += 2 if ord(char) > 0xFFFF else 1
    return units


def text_slice(line_text: str, start: int, end: int | None = None) -> str:
    """The letters between two characters, counted as a language server counts them."""
    encoded = line_text.encode()
    stop = len(encoded) if end is None else utf16_to_byte(line_text, end)
    return encoded[utf16_to_byte(line_text, start) : stop].decode(errors="ignore")


def utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le", "surrogatepass")) // 2
