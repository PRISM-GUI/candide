"""Zephyr, the operating system for microcontrollers: which projects are built with it, where it and its compilers are, and what
its commands need. Nothing of it is Candide's: the user installs it."""

from __future__ import annotations

import itertools
import os
import pathlib
import re
import shutil
import stat
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

from candide.core.files import read_regular

PAGE = "https://docs.zephyrproject.org/latest/develop/getting_started/index.html"
PATH = "ZEPHYR_BASE"  # the variable that names Zephyr itself
SDK = "ZEPHYR_SDK_INSTALL_DIR"
VARIANT = "ZEPHYR_TOOLCHAIN_VARIANT"
GNUARMEMB = "gnuarmemb"
NATIVE = "native_sim"  # the board that is this computer
_TOOLCHAIN = "GNUARMEMB_TOOLCHAIN_PATH"
_GCC = "arm-none-eabi-gcc"
_WEST = "west"
_WORKSPACE = ".west"
_ENVIRONMENTS = (".venv", "venv")  # of Python, beside .west
_SCRIPTS = "Scripts" if os.name == "nt" else "bin"
_CMAKE = "share/zephyr-package/cmake/ZephyrConfig.cmake"
_SDK_CMAKE = "cmake/Zephyr-sdkConfig.cmake"
_USUAL_SDK = ("/usr", "/usr/local", "/opt", "", ".local", ".local/opt", "bin")  # where CMake finds a Zephyr SDK alone
_FIND = re.compile(r"^[^#\n]*find_package\s*\(\s*Zephyr\b", re.MULTILINE | re.IGNORECASE)
_CACHED_BOARD = re.compile(r"^CACHED_BOARD:\w+=(\S+)$", re.MULTILINE)
_BOARD = re.compile(r"\w[\w.-]*(?:@[\w.-]+)?(?:/[\w.-]+)*")
_LISTED = "\t".join(("{name}", "{full_name}", "{qualifiers}", "{revisions}", "{revision_default}"))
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
    """The west workspace `root` is in, looking up from it; None when it is in none, or in one that is not the user's: programs of it are run."""
    folder = pathlib.Path(root)
    folder = folder if folder.is_dir() else folder.parent
    found = _nearest_workspace(folder)
    return found if found is not None and _is_the_users(found) and _is_the_users(found / _WORKSPACE) else None


def refusal(*folders: pathlib.Path) -> str:
    """Why nothing is run for the application in these folders: `west`, started in one, would use a workspace that is another user's."""
    others = (_nearest_workspace(folder) for folder in folders if workspace_of(folder) is None)
    found = next(filter(None, others), None)
    return "" if found is None else f"{found} holds a west workspace of another user, or that anybody can write in: what it says would be run"


def _nearest_workspace(folder: pathlib.Path) -> pathlib.Path | None:
    return next((found for found in (folder, *folder.parents) if (found / _WORKSPACE).is_dir()), None)


def _is_the_users(folder: pathlib.Path) -> bool:
    """Not another user's, nor one that anybody writes in, as /tmp. Windows says neither."""
    if os.name == "nt":
        return True
    said = folder.stat()
    return said.st_uid == os.getuid() and not said.st_mode & stat.S_IWOTH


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
    return re.split("[/@]", target_of(cache))[0]


def boards_argvs(west_program: str, own: pathlib.Path) -> list[list[str]]:
    """What lists the boards Zephyr and the project have (`own`: its folder); the next one when a Zephyr older than 3.7 refuses the first."""
    argv = [west_program, "boards", *(["--board-root", str(own)] if (own / "boards").is_dir() else [])]
    return [[*argv, "-f", _LISTED], [*argv, "-f", "{name}"]]


def boards(listed: str) -> list[Known]:
    """The boards of this listing, by title: each as CMake takes it, with its processor and its revision where there are several."""
    lines = (line.split("\t") for line in listed.splitlines() if line.strip())
    found = [Known(name, title) for said in lines for name, title in _targets(*said, *[""] * (5 - len(said)))]
    return sorted(found, key=lambda known: (known.title.lower(), known.name))


def _targets(name: str, title: str, qualifiers: str, revisions: str, usual: str, *_more: str) -> Iterator[tuple[str, str]]:
    parts = _several(qualifiers)
    whole = [part for part in parts if "/" not in part]
    if len(whole) == 1 and all(part.startswith(f"{whole[0]}/") for part in parts if part not in whole):
        parts = ["" if part in whole else part for part in parts]  # its only processor needs no name
    for revision in ("", *(each for each in _several(revisions) if each != usual)):
        for part in parts or [""]:
            yield f"{name}{revision and '@'}{revision}{part and '/'}{part}", title or name


def _several(said: str) -> list[str]:
    return [each for each in said.split(",") if each and each != "None"]


def is_board(name: str) -> bool:
    """Whether it can be one: `nucleo_f446re`, `arduino_uno_r4@wifi`, `nrf5340dk/nrf5340/cpuapp`. CMake knows which ones there are."""
    return _BOARD.fullmatch(name) is not None


def title_of(folders: Iterable[str | pathlib.Path], name: str) -> str:
    """What the file of the board `name` calls it; `name` when none is found."""
    files = (file for folder in folders for depth in ("*", "*/*") for file in pathlib.Path(folder).glob(f"{depth}/{name}/board.yml"))
    text = next((text for file in files if (text := _read(file)) is not None), "")
    lines = [line.strip().removeprefix("- ").partition(":") for line in text.splitlines()]
    named = itertools.dropwhile(lambda said: (said[0], _plain(said[2])) != ("name", name), lines)
    return next((_plain(value) for key, _colon, value in named if key == "full_name"), name)


def _plain(value: str) -> str:
    return value.strip().strip("\"'")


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
        return read_regular(path, _BIG, allow_symlink=True).decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return None
