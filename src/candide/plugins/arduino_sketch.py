"""An Arduino sketch: a folder with a .ino file of its name, and sketch.yaml, where arduino-cli reads its board. A library of
Arduino is a folder with library.properties, whose sketches are its examples. Pure, but for reading them."""

from __future__ import annotations

import json
import pathlib
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

import yaml

from candide.core.files import read_regular
from candide.core.programs import find
from candide.core.serial_port import FASTEST

FILE = "sketch.yaml"
LIBRARY = "library.properties"  # of a library of Arduino
CLI = "arduino-cli"  # in the PATH, and never the project's own: it would run what its files name
_BOARDS = pathlib.Path(__file__).parent.parent / "boards" / "arduino" / "usual.toml"
_SKETCH = re.compile(r"\w[\w.-]*\.ino", re.ASCII)  # https://docs.arduino.cc/arduino-cli/sketch-specification/
_FQBN = re.compile(r"[\w.-]+:[\w.-]+:[\w.-]+(?::[\w.-]+=[\w.-]+(?:,[\w.-]+=[\w.-]+)*)?", re.ASCII)
_DEFAULT = re.compile(r"^default_fqbn:.*$", re.MULTILINE)
_ONLY_NAMES = {"default_fqbn", "default_port", "default_port_config", "default_programmer", "default_protocol"}
_SPEED = re.compile(r"^[^/\n]*\bSerial\.begin\s*\(\s*([0-9]{1,8})\b", re.MULTILINE)
_NUMBER = re.compile(r"\d+")
_EXAMPLES = "examples"
_DEPTHS = (3, 4)  # of the parts of an example's sketch: examples, a name, its .ino file; or a group between them
_MOST_BYTES = 1 << 20  # of library.properties


class ArduinoError(ValueError):
    """What was asked cannot be done; the message says why."""


class NoBoard(ArduinoError):
    """The sketch does not say which board it is for."""


@dataclass(frozen=True)
class Board:
    fqbn: str  # arduino-cli's name for it: vendor:platform:board, and its options
    title: str
    usb: tuple[str, ...] = ()

    @property
    def platform(self) -> str:
        return ":".join(self.fqbn.split(":")[:2])


def main_file(root: pathlib.Path) -> pathlib.Path | None:
    """The .ino file named as the folder; in a copy of the folder that has another name, the only one."""
    found = sorted(path for path in root.glob("*.ino") if _SKETCH.fullmatch(path.name))
    own = root / f"{root.name}.ino"
    return own if own in found else found[0] if len(found) == 1 else None


def cli(root: pathlib.Path) -> str:
    """arduino-cli, found outside `root`; "" when it is not installed."""
    return find(CLI, outside=[root]) or ""


def is_library(root: pathlib.Path) -> bool:
    """Whether the folder is a library of Arduino: a regular library.properties that names it."""
    try:
        said = read_regular(root / LIBRARY, _MOST_BYTES, allow_symlink=False).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False  # none, a link, or not text
    return any(line.startswith("name=") and line.partition("=")[2].strip() for line in said.splitlines())


def example_sketches(files: Iterable[str]) -> tuple[str, ...]:
    """The sketches of a library's examples, by their paths in the project: `examples/a/a.ino`, or one group deeper
    (`examples/GROUP/a/a.ino`). From the files the workspace listed: the disk is not walked."""
    return tuple(sorted(path for path in files if _is_an_example(path)))


def _is_an_example(path: str) -> bool:
    """Whether it is `examples/a/a.ino`, or `examples/GROUP/a/a.ino`: a sketch named as the folder of its name."""
    parts = path.split("/")
    return parts[0] == _EXAMPLES and len(parts) in _DEPTHS and bool(_SKETCH.fullmatch(parts[-1])) and parts[-1].removesuffix(".ino") == parts[-2]


@cache
def usual_boards() -> dict[str, Board]:
    said = tomllib.loads(_BOARDS.read_text(encoding="utf-8"))
    return {fqbn: Board(fqbn, each["title"], tuple(each["usb"])) for fqbn, each in said.items()}


def board_of(fqbn: str) -> Board:
    if not _FQBN.fullmatch(fqbn):
        raise ArduinoError(f"{fqbn!r} is no name of a board: they are as arduino:avr:uno")
    short = ":".join(fqbn.split(":")[:3])
    known = usual_boards().get(fqbn) or usual_boards().get(short)
    return Board(fqbn, known.title, known.usb) if known else Board(fqbn, fqbn)


def said_board(text: str) -> Board | None:
    """The board sketch.yaml names, by its default profile or alone."""
    said = _read(text)
    if profile := _word(said, "default_profile"):
        profiles = said.get("profiles")
        chosen = profiles.get(profile) if isinstance(profiles, dict) else None
        fqbn = _word(chosen, "fqbn") if isinstance(chosen, dict) else ""
    else:
        fqbn = _word(said, "default_fqbn")
    return board_of(fqbn) if fqbn else None


def may_download(text: str) -> bool:
    """Whether arduino-cli could fetch a compiler for a sketch that says this, as it does for a profile, even when it only
    looks and the board is given beside it."""
    return not _read(text).keys() <= _ONLY_NAMES


def with_board(text: str, fqbn: str) -> str:
    """sketch.yaml naming another board; the rest of it stays as it is."""
    if profile := _word(_read(text), "default_profile"):
        raise ArduinoError(f"{FILE} has the board in its profile {profile}: change it there")
    line = f"default_fqbn: {board_of(fqbn).fqbn}"
    if _DEFAULT.search(text):
        return _DEFAULT.sub(line, text)
    return "\n".join(filter(None, [text.rstrip("\n"), line])) + "\n"


def _word(said: dict, name: str) -> str:
    """A list made of aliases of itself could be written out without end: only text is taken."""
    if not isinstance(value := said.get(name) or "", str):
        raise ArduinoError(f"{FILE}: {name} is a word")
    return value


def _read(text: str) -> dict:
    try:
        said = yaml.safe_load(text) or {}
    except (yaml.YAMLError, RecursionError) as error:
        raise ArduinoError(f"{FILE}: {' '.join(str(error).split())}") from error
    if not isinstance(said, dict):
        raise ArduinoError(f"{FILE} is made of names and values, as default_fqbn: arduino:avr:uno")
    return said


def speed_of(sources: Iterable[str], usual: int = 9600) -> int:
    """That of the serial port, as the sketch asks for it."""
    said = next((int(found.group(1)) for text in sources if (found := _SPEED.search(text))), usual)
    return said if 0 < said <= FASTEST else usual


def usage(lines: Iterable[str]) -> str:
    """How full the chip is, from the two lines a compilation ends with."""
    said = list(lines)
    parts = [(_part(said, "Sketch uses"), "flash used"), (_part(said, "Global variables use"), "RAM")]
    return ", ".join(f"{part:.1f} % of the {name}" for part, name in parts if part is not None)


def _part(lines: list[str], start: str) -> float | None:
    """"Sketch uses 924 bytes (2%) of program storage space. Maximum is 32256 bytes.\""""
    numbers = next(([int(number) for number in _NUMBER.findall(line)] for line in lines if line.startswith(start) and "Maximum" in line), None)
    return 100 * numbers[0] / numbers[-1] if numbers and numbers[-1] else None


def installed_platforms(report: str) -> set[str] | None:
    """From `arduino-cli core list --json`; None when it does not say."""
    try:
        return {platform["id"] for platform in json.loads(report)["platforms"] or [] if platform.get("installed_version")}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def installed_boards(report: str) -> list[Board]:
    """From `arduino-cli board listall --json`."""
    try:
        said = json.loads(report)["boards"] or []
        return [Board(each["fqbn"], usual_boards()[each["fqbn"]].title if each["fqbn"] in usual_boards() else each["name"]) for each in said if _FQBN.fullmatch(each.get("fqbn") or "")]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []
