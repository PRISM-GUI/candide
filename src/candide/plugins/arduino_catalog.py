"""The libraries of Arduino's catalogue, and which one a sketch needs for `#include <DHT.h>`. Pure."""

from __future__ import annotations

import json
import pathlib
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace

# The headers whose library neither says that it has them, nor is named after them.
_KNOWN = {"LiquidCrystal_I2C.h": "LiquidCrystal I2C", "DHT.h": "DHT sensor library", "Adafruit_Sensor.h": "Adafruit Unified Sensor", "TM1637Display.h": "TM1637", "U8g2lib.h": "U8g2"}
_NAME = re.compile(r"[^\W_][\w .+-]*")  # the catalogue's rule for one: it goes to arduino-cli as an argument
_NO_HEADER = re.compile(r"(?:fatal error|error): ([\w./+-]+\.(?:h|hpp)): No such file or directory")
_NO_PLATFORM = re.compile(r"Platform '([\w.-]+:[\w.-]+)' not found")
_MAIL = re.compile(r"\s*<[^>]*>")
_APART = re.compile(r"[\W_]+")
_SAYS_LITTLE = re.compile(r"(\W(arduino|library))+$", re.IGNORECASE)  # "Adafruit GFX Library" has Adafruit_GFX.h
_MOST_NEAR = 30


@dataclass(frozen=True)
class Library:
    name: str
    author: str = ""
    about: str = ""
    headers: tuple[str, ...] = ()
    used_by: int = 0  # how many others need it
    installed: bool = False

    def __str__(self) -> str:
        by = f", by {self.author}" if self.author else ""
        return f"{self.name}{by}{': ' if self.about else ''}{self.about}{'  (installed)' if self.installed else ''}"


@dataclass(frozen=True)
class Example:
    library: str
    name: str
    folder: pathlib.Path


@dataclass(frozen=True)
class Lack:
    """What the last build failed without. `sure`: the first of `libraries` is the one to install."""

    platform: str = ""  # "arduino:avr", with the compiler of its boards
    header: str = ""
    libraries: tuple[Library, ...] = ()
    sure: bool = False


def lacks(lines: Iterable[str]) -> Lack:
    text = "\n".join(lines)
    platform, header = _NO_PLATFORM.search(text), _NO_HEADER.search(text)
    return Lack(platform.group(1) if platform else "", header.group(1) if header else "")


def catalog(report: str, installed: Iterable[str] = ()) -> list[Library]:
    """From `arduino-cli lib search --json --omit-releases-details ""`, those many others need first."""
    entries = [(each["name"], each.get("latest") or {}) for each in _read(report, "libraries") if _NAME.fullmatch(str(each.get("name")))]
    used = Counter(str(each.get("name")) for _name, latest in entries for each in latest.get("dependencies") or [])
    there = set(installed)
    found = [
        Library(
            name, _MAIL.sub("", str(latest.get("author") or "")).strip(), " ".join(str(latest.get("sentence") or "").split()),
            tuple(map(str, latest.get("provides_includes") or [])), used[name], name in there,
        )
        for name, latest in entries
    ]
    return sorted(found, key=lambda library: (-library.used_by, library.name.lower()))


def installed(report: str) -> list[str]:
    """From `arduino-cli lib list --json`."""
    return [str(each["library"]["name"]) for each in _read(report, "installed_libraries") if isinstance(each.get("library"), dict)]


def examples(report: str) -> list[Example]:
    """From `arduino-cli lib examples --json`."""
    libraries = [each["library"] for each in _read(report, "examples") if isinstance(each.get("library"), dict)]
    found = [(str(library.get("name")), pathlib.Path(str(folder))) for library in libraries for folder in library.get("examples") or []]
    return sorted((Example(library, folder.name, folder) for library, folder in found), key=lambda each: (each.library.lower(), each.name.lower()))


def for_header(header: str, libraries: Iterable[Library]) -> Lack:
    """The libraries that may have the header, the likeliest first. Few say which they have, so their names count too."""
    there = list(libraries)
    stem, known = pathlib.PurePosixPath(header).stem, _KNOWN.get(header)
    named = [library for library in there if library.name == known or _plain(library.name) == _plain(stem)]
    says = [library for library in there if header in library.headers and library not in named]
    words = set(_APART.split(stem.lower())) - {""}
    near = [library for library in there if words <= set(_APART.split(f"{library.name} {library.about}".lower())) and library not in named and library not in says]
    sure = bool(named) or bool(says) and (len(says) == 1 or says[0].used_by > 2 * says[1].used_by)
    return Lack(header=header, libraries=tuple([*named, *says, *near][:_MOST_NEAR]), sure=sure)


def with_choices(lack: Lack, libraries: Iterable[Library]) -> Lack:
    return replace(for_header(lack.header, libraries), platform=lack.platform) if lack.header else lack


def is_name(name: str) -> bool:
    return bool(_NAME.fullmatch(name))


def _plain(name: str) -> str:
    return _APART.sub("", _SAYS_LITTLE.sub("", name).lower())


def _read(report: str, key: str) -> list[dict]:
    try:
        said = json.loads(report).get(key)
    except (ValueError, AttributeError):
        return []
    return [each for each in said if isinstance(each, dict)] if isinstance(said, list) else []
