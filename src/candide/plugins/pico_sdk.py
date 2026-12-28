"""The Raspberry Pi Pico's SDK: where it is installed, and which projects are built with it. Nothing of it is Candide's: the
user installs it."""

from __future__ import annotations

import os
import pathlib
import re
from collections.abc import Mapping

PAGE = "https://github.com/raspberrypi/pico-sdk#quick-start-your-own-project"
PATH = "PICO_SDK_PATH"
_REPOSITORY = "https://github.com/raspberrypi/pico-sdk.git"  # its main branch is the last release
_USUAL = ("pico/pico-sdk", "pico-sdk", ".pico-sdk/sdk/*")  # in the home folder; the last is the Visual Studio Code extension's
_SYSTEM = pathlib.Path("/usr/share/pico-sdk")
_IMPORT = re.compile(r"[^#\n]*include\s*\([^)\n]*pico_sdk_import\.cmake")
_BLOCK = re.compile(r"[ \t]*(if|else|elseif|endif)[ \t]*\(", re.IGNORECASE)
_WHEN_ASKED = re.compile(r"\bPICO_(?:SDK_PATH|BOARD|PLATFORM)\b")
_NOT = re.compile(r"\bNOT\b")
_CACHED_BOARD = re.compile(r"^PICO_BOARD:\w+=(\S+)$", re.MULTILINE)
_SAID_BOARD = re.compile(r'^[^#\n]*set\s*\(\s*PICO_BOARD\s+"?(\w+)', re.MULTILINE)
_BOARDS = {"pico": "pico", "pico_w": "pico", "pico2": "pico2", "pico2_w": "pico2"}  # a W is the same chip and flash, with a radio
_FETCH = "PICO_SDK_FETCH_FROM_GIT"
_EXTENSION = ".pico-sdk/cmake/pico-vscode.cmake"


def find(environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None) -> pathlib.Path | None:
    said, folder = environment.get(PATH), home or pathlib.Path.home()
    usual = [path for place in _USUAL for path in sorted(folder.glob(place), key=_version, reverse=True)]
    places = [*([pathlib.Path(said)] if said else []), *usual, _SYSTEM]
    return next((path for path in places if (path / "pico_sdk_init.cmake").is_file()), None)


def _version(path: pathlib.Path) -> tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", path.name))


def has_usb(sdk: pathlib.Path) -> bool:
    """Not when it was cloned without its submodules."""
    return (sdk / "lib" / "tinyusb" / "src" / "tusb.h").is_file()


def get_command(home: pathlib.Path | None = None) -> str:
    folder = (home or pathlib.Path.home()) / "pico" / "pico-sdk"
    return f'git clone --depth 1 --recurse-submodules --shallow-submodules {_REPOSITORY} "{folder}"'


def usb_command(sdk: pathlib.Path) -> str:
    return f'git -C "{sdk}" submodule update --init lib/tinyusb'


def is_pico(cmake: str) -> bool:
    """Whether a CMakeLists.txt is a project's of the SDK, and not one that can be built for a Pico too when it is told so."""
    asked: list[bool] = []  # by each `if` around the line: whether it is only for who gives the SDK
    for line in cmake.splitlines():
        if _IMPORT.match(line) and not any(asked):
            return True
        if (word := _BLOCK.match(line)) is None:
            continue
        arm = word[1].lower()
        if arm == "if":
            asked.append(_when_asked(line))
        elif asked and asked.pop() is not None and arm != "endif":
            asked.append(arm == "elseif" and _when_asked(line))
    return False


def _when_asked(line: str) -> bool:
    """Whether a block asks for the SDK's own variables, and for nothing else."""
    return _WHEN_ASKED.search(line) is not None and _NOT.search(line) is None


def brings_its_own(cmake: str, environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None) -> bool:
    """Whether the project gets the SDK by itself. One made by the Visual Studio Code extension asks the extension's file, when it is there."""
    by_extension = "picoVscode" in cmake and ((home or pathlib.Path.home()) / _EXTENSION).is_file()
    return by_extension or _FETCH in environment or _FETCH in cmake


def environment_for(cmake: str) -> dict[str, str]:
    """For a program of the computer that reads the SDK, as picotool, wherever it is installed."""
    return {PATH: str(sdk)} if PATH in cmake and (sdk := find()) is not None else {}


def lacks(reason: str) -> bool:
    """`reason`: why a build was not set up."""
    return PATH in reason and find() is None


def board_name(cache: str, cmake: str) -> str:
    """Candide's name for the board a build folder is for, else for the one the project names; "" when it has none."""
    said = _CACHED_BOARD.search(cache) or _SAID_BOARD.search(cmake)
    return _BOARDS.get(said.group(1), "") if said else "pico"  # the SDK's own usual one
