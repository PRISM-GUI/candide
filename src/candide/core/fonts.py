"""The fonts of this machine made for code: every character as wide as the others. Read from the font files
themselves (https://learn.microsoft.com/typography/opentype/spec/otff), so that no other program is needed."""

from __future__ import annotations

import os
import pathlib
import struct
import sys
from collections.abc import Iterator

_MOST_FILES = 20_000
_LONGEST_NAME_TABLE = 256 * 1024
_FAMILY, _STYLE, _FAMILY_OF_ALL, _STYLE_OF_ALL = 1, 2, 16, 17  # the ids of a name table
_REGULAR = ("regular", "book", "roman", "normal")


def code_fonts(folders: list[pathlib.Path] | None = None) -> dict[str, pathlib.Path]:
    """Family -> the file of its regular face, by name."""
    found: dict[str, pathlib.Path] = {}
    for family, file in _code_fonts(font_folders() if folders is None else folders):
        found.setdefault(family, file)
    return dict(sorted(found.items(), key=lambda each: each[0].casefold()))


def file_of(family: str) -> str:
    """What prism.run takes as its font for code: "" for its own, also when this machine has no `family`."""
    if not family:
        return ""
    return next((str(file) for name, file in _code_fonts(font_folders()) if name == family), "")


def font_folders() -> list[pathlib.Path]:
    home = pathlib.Path.home()
    if sys.platform == "darwin":
        return [home / "Library/Fonts", pathlib.Path("/Library/Fonts"), pathlib.Path("/System/Library/Fonts")]
    if sys.platform == "win32":
        local = pathlib.Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local"))
        return [local / "Microsoft/Windows/Fonts", pathlib.Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "Fonts"]
    data = pathlib.Path(os.environ.get("XDG_DATA_HOME") or home / ".local/share")
    shared = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return [data / "fonts", home / ".fonts", *(pathlib.Path(each) / "fonts" for each in shared if each.startswith("/"))]


def _code_fonts(folders: list[pathlib.Path]) -> Iterator[tuple[str, pathlib.Path]]:
    for file in _files(folders):
        if family := _family_of_code_font(file):
            yield family, file


def _files(folders: list[pathlib.Path]) -> Iterator[pathlib.Path]:
    left = _MOST_FILES
    for folder in folders:
        for where, _folders, names in os.walk(folder):
            for name in sorted(names):
                left -= 1
                if left < 0:
                    return
                if name.lower().endswith((".ttf", ".otf", ".ttc")):
                    yield pathlib.Path(where, name)


def _family_of_code_font(file: pathlib.Path) -> str:
    """Its family when it is a regular face for code; "" for another, or one that cannot be read."""
    try:
        if not file.is_file():
            return ""
        with file.open("rb") as font:
            tables = _tables(font)
            if not _is_fixed(font, tables["post"][0]):
                return ""
            names = _names(font, *tables["name"])
    except (OSError, ValueError, KeyError, struct.error):
        return ""
    style = names.get(_STYLE_OF_ALL) or names.get(_STYLE, "")
    family = names.get(_FAMILY_OF_ALL) or names.get(_FAMILY, "")
    return family if style.lower() in _REGULAR and family.isprintable() else ""


def _tables(font) -> dict[str, tuple[int, int]]:
    """Name -> where a table starts, and its length. Of a file of several fonts, the first: the one PRISM opens."""
    start = 0
    if font.read(4) == b"ttcf":
        font.seek(12)
        (start,) = struct.unpack(">I", font.read(4))
    font.seek(start)
    kind, count = struct.unpack(">4sH", font.read(6))
    if kind not in (b"\0\1\0\0", b"OTTO", b"true"):
        raise ValueError("it is no font")
    font.seek(start + 12)
    records = struct.iter_unpack(">4sIII", font.read(16 * count))
    return {tag.decode("latin-1"): (start, length) for tag, _sum, start, length in records}


def _is_fixed(font, post: int) -> bool:
    font.seek(post + 12)
    return struct.unpack(">I", font.read(4))[0] != 0


def _names(font, start: int, length: int) -> dict[int, str]:
    """The font's names in English, by id."""
    font.seek(start)
    table = font.read(min(length, _LONGEST_NAME_TABLE))
    _format, count, texts = struct.unpack_from(">HHH", table)
    found: dict[int, str] = {}
    for record in range(count):
        platform, _encoding, language, name, size, at = struct.unpack_from(">6H", table, 6 + 12 * record)
        if (platform, language) not in ((3, 0x409), (1, 0)):
            continue
        said = table[texts + at : texts + at + size].decode("utf-16-be" if platform == 3 else "mac-roman", "replace")
        if platform == 3 or name not in found:
            found[name] = said.strip()
    return found
