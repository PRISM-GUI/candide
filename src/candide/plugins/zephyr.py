"""Zephyr, the operating system for microcontrollers: which projects are built with it, where it and its compilers are, and what
its commands need. Nothing of it is Candide's: the user installs it."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

PAGE = "https://docs.zephyrproject.org/latest/develop/getting_started/index.html"
PATH = "ZEPHYR_BASE"  # the variable that names Zephyr itself
SDK = "ZEPHYR_SDK_INSTALL_DIR"
VARIANT = "ZEPHYR_TOOLCHAIN_VARIANT"
GNUARMEMB = "gnuarmemb"
_TOOLCHAIN = "GNUARMEMB_TOOLCHAIN_PATH"
_GCC = "arm-none-eabi-gcc"
_WEST = "west"
_WORKSPACE = ".west"
_ENVIRONMENTS = (".venv", "venv")  # of Python, beside .west
_SCRIPTS = "Scripts" if os.name == "nt" else "bin"
_CMAKE = "share/zephyr-package/cmake/ZephyrConfig.cmake"
_SDK_CMAKE = "cmake/Zephyr-sdkConfig.cmake"
_USUAL_SDK = ("/usr", "/usr/local", "/opt", "", ".local", ".local/opt", "bin")  # where CMake finds a Zephyr SDK alone
_FIND = re.compile(r"^[^#\n]*find_package\s*\(\s*Zephyr\b", re.MULTILINE)
_CACHED_BOARD = re.compile(r"^CACHED_BOARD:\w+=(\S+)$", re.MULTILINE)
_NAMED = re.compile(r"^(\s*)(?:-\s+)?(name|full_name):\s*(.+?)\s*$")
_BIG = 100_000  # bytes: a board's file is a few lines, and these are read before anyone asked


@dataclass(frozen=True)
class Install:
    base: pathlib.Path  # Zephyr itself: the folder ZEPHYR_BASE names
    programs: pathlib.Path | None  # the folder of the Python environment's programs


@dataclass(frozen=True)
class Known:
    """A board Zephyr has, as it names it and as it calls it."""

    name: str
    title: str


def is_zephyr(cmake: str) -> bool:
    """Whether a CMakeLists.txt is an application's of Zephyr."""
    return _FIND.search(cmake) is not None


def find(root: str | pathlib.Path, environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None) -> Install | None:
    """Zephyr for the project in `root`: the one ZEPHYR_BASE names, else the one of the west workspace it is in, else the one of
    `~/zephyrproject`, as the documentation makes it."""
    folder = home or pathlib.Path.home()
    workspace = workspace_of(root)
    named = [pathlib.Path(environment[PATH])] if environment.get(PATH) else []
    places = [*named, *([workspace] if workspace is not None else []), folder / "zephyrproject"]
    return next((install for place in places if (install := _install(place)) is not None), None)


def workspace_of(root: str | pathlib.Path) -> pathlib.Path | None:
    """The west workspace `root` is in, looking up from it; None when it is in none."""
    folder = pathlib.Path(root)
    folder = folder if folder.is_dir() else folder.parent
    return next((found for found in (folder, *folder.parents) if (found / _WORKSPACE).is_dir()), None)


def _install(place: pathlib.Path) -> Install | None:
    """`place`: Zephyr's own folder, or the west workspace that holds it."""
    base = _zephyr_in(place)
    return None if base is None else Install(base, _programs_of(base))


def _zephyr_in(place: pathlib.Path) -> pathlib.Path | None:
    if _is_zephyr(place):
        return place
    return next((base for base in _bases_of(place) if _is_zephyr(base)), None)


def _is_zephyr(folder: pathlib.Path) -> bool:
    return (folder / _CMAKE).is_file()


def _bases_of(workspace: pathlib.Path) -> list[pathlib.Path]:
    """Where the config of the west workspace `workspace` says Zephyr is: its `[zephyr] base` and its `[manifest] path`, both
    relative to it."""
    said = _read(workspace / _WORKSPACE / "config")
    if said is None:
        return []
    names = [_said_in(said, "zephyr", "base"), _said_in(said, "manifest", "path")]
    return [workspace / name for name in names if name and _stays_below(name)]


def _stays_below(name: str) -> bool:
    """A workspace that was cloned names no other folder of the computer."""
    path = pathlib.PurePath(name)
    return not path.is_absolute() and not path.drive and ".." not in path.parts


def _programs_of(base: pathlib.Path) -> pathlib.Path | None:
    """The folder of the Python environment's programs: `.venv` or `venv` beside `.west`."""
    workspace = next((folder for folder in (base, base.parent) if (folder / _WORKSPACE).is_dir()), None)
    if workspace is None:
        return None
    return next((made for name in _ENVIRONMENTS if (made := workspace / name / _SCRIPTS).is_dir()), None)


def environment(install: Install, path: str, environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None) -> dict[str, str]:
    """What its commands need, over `path`, the PATH there is. An ARM GCC does for ARM boards when there is no Zephyr SDK, but
    only when the project does not say which toolchain it wants."""
    said = {PATH: str(install.base), "PATH": os.pathsep.join([*([str(install.programs)] if install.programs else []), path])}
    if environment.get(VARIANT) or has_sdk(environment, home) is not None:
        return said
    if (gcc := shutil.which(_GCC, path=said["PATH"])) is None:
        return said
    return {**said, VARIANT: GNUARMEMB, _TOOLCHAIN: str(pathlib.Path(gcc).parent.parent)}


def has_sdk(environment: Mapping[str, str] = os.environ, home: pathlib.Path | None = None) -> pathlib.Path | None:
    """The Zephyr SDK, which CMake finds alone: the one `ZEPHYR_SDK_INSTALL_DIR` names, else the newest where CMake looks."""
    if said := environment.get(SDK):
        return pathlib.Path(said) if (pathlib.Path(said) / _SDK_CMAKE).is_file() else None
    folder = home or pathlib.Path.home()
    found = [path for place in _USUAL_SDK for path in _sdk_folders(place, folder)]
    return max(found, key=_version, default=None)


def _sdk_folders(place: str, home: pathlib.Path) -> list[pathlib.Path]:
    there = pathlib.Path(place) if place.startswith(("/", "\\")) else home / place
    return [path for path in there.glob("zephyr-sdk-*") if (path / _SDK_CMAKE).is_file()]


def _version(path: pathlib.Path) -> tuple[int, ...]:
    return tuple(int(number) for number in re.findall(r"\d+", path.name))


def target_of(cache: str) -> str:
    """What a build folder was set up for: a board, with its processor when it has several (`nrf5340dk/nrf5340/cpuapp`); "" when the
    cache does not say."""
    found = _CACHED_BOARD.search(cache)
    return found.group(1) if found else ""


def board_of(cache: str) -> str:
    """The board alone: `nrf5340dk`."""
    return target_of(cache).partition("/")[0]


def boards(folders: Iterable[str | pathlib.Path]) -> list[Known]:
    """The boards these folders have (`<folder>/VENDOR/NAME/board.yml`), by title: Zephyr's own, and the project's."""
    found: dict[str, Known] = {}
    for folder in folders:
        if (path := pathlib.Path(folder)).is_dir():
            found.update({known.name: known for known in _known_in(path)})
    return sorted(found.values(), key=lambda known: known.title)


def title_of(folders: Iterable[str | pathlib.Path], name: str) -> str:
    """What the file of the board `name` calls it, without reading those of the others; `name` when none is found."""
    files = (file for folder in folders for depth in ("*", "*/*") for file in pathlib.Path(folder).glob(f"{depth}/{name}/board.yml"))
    text = next((text for file in files if (text := _read(file)) is not None), "")
    return next((known.title for known in _boards_in(text) if known.name == name), name)


def _known_in(folder: pathlib.Path) -> list[Known]:
    """Each board a file of the folder names; a few boards are a folder deeper."""
    files = [*folder.glob("*/*/board.yml"), *folder.glob("*/*/*/board.yml")]
    return [known for file in sorted(files) for known in _known_at(file)]


def _known_at(file: pathlib.Path) -> list[Known]:
    """The boards of a board.yml: the long names of its own files when a board runs on several processors."""
    text = _read(file)
    if text is None:
        return []
    named = _boards_in(text)
    titles = {known.name: known.title for known in named}
    return [Known(known.name, titles.get(known.name.partition("/")[0], known.title)) for known in _identifiers(file.parent)] or named


def _identifiers(folder: pathlib.Path) -> list[Known]:
    """The names of a board that runs on several processors, from the `*.yaml` files beside board.yml: `nrf5340dk/nrf5340/cpuapp`."""
    found = [known for file in sorted(folder.glob("*.yaml")) if (known := _identified(_read(file) or "")) is not None]
    return found if any("/" in known.name for known in found) else []


def _identified(text: str) -> Known | None:
    name = _said(text, "identifier")
    return None if not name else Known(name, _said(text, "name") or name)


def _boards_in(text: str) -> list[Known]:
    """Each board a board.yml names: alone under `board:`, or in a `boards:` list, with the `full_name` under it."""
    found: list[tuple[str, str]] = []
    for line in text.splitlines():
        if (named := _NAMED.match(line)) is None:
            continue
        key, value, depth = named.group(2), named.group(3).strip("\"'"), len(named.group(1))
        if key == "name" and depth == 2:
            found.append((value, value))
        elif key == "full_name" and 2 <= depth <= 4 and found and found[-1][0] == found[-1][1]:
            found[-1] = (found[-1][0], value)
    return [Known(name, title) for name, title in found]


def _said(text: str, key: str) -> str:
    found = re.search(rf"^\s*{key}:\s*(.+?)\s*$", text, re.MULTILINE)
    return found.group(1).strip("\"'") if found else ""


def _said_in(text: str, section: str, key: str) -> str:
    """What an INI file sets `key` to, inside `[section]`."""
    inside = ""
    for line in text.splitlines():
        said = line.strip()
        if said.startswith("["):
            inside = said.strip("[]").strip()
        elif inside == section and "=" in said and not said.startswith(("#", ";")):
            name, _, value = said.partition("=")
            if name.strip() == key:
                return value.strip()
    return ""


def west(path: str) -> str:
    """West's program, on `path`: the Python environment's own, else the one a shell finds."""
    return shutil.which(_WEST, path=path) or _WEST


def _read(path: pathlib.Path) -> str | None:
    """Its text; None for one that cannot be read, or that is not a small text file."""
    try:
        if path.stat().st_size > _BIG:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
