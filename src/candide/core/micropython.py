"""What a MicroPython project is, without running anything: the modules only a board has, the files that go on it, and the numbers of
the usual boards."""

from __future__ import annotations

import fnmatch
import pathlib
import re
from collections.abc import Callable, Collection, Iterable

# The names that say a program is for a board by themselves. `network`, `bluetooth`, `neopixel`, `zephyr`, `dht` and `stm` are names
# of packages of PyPI too, and `micropython` is in CircuitPython and Blinka: they tell nothing alone, so they are not here.
MODULES = frozenset({
    "machine", "rp2", "esp32", "esp", "pyb", "umachine", "utime", "uos", "usys", "ujson", "uasyncio", "ubinascii",
    "ustruct", "usocket", "uselect", "ure", "ucollections", "uhashlib", "framebuf", "ubluetooth", "lcd160cr",
})
# Those that only a program of the computer uses.
_OF_THE_COMPUTER = frozenset({
    "argparse", "subprocess", "pathlib", "shutil", "tempfile", "tkinter", "numpy", "matplotlib", "pandas", "scipy", "serial", "requests", "pytest",
    "PIL", "threading", "multiprocessing", "http", "urllib", "ctypes", "dataclasses", "importlib", "glob", "getpass", "webbrowser", "setuptools", "click", "bleak",
})
# What its own USB socket may show as, for the usual boards: a Pico, an ESP32 with its own USB, a CP210x, a CH340, a CH9102, an
# FTDI, a pyboard.
USB = ("2e8a:0005", "2e8a:0009", "303a:1001", "303a:4001", "10c4:ea60", "1a86:7523", "1a86:55d4", "0403:6001", "f055:9800")
# Only what it imports in any case: one in a `try` or an `if` is of a file that runs on the computer too.
_IMPORT = re.compile(r"^import[ \t]+([^#\n;]+)", re.MULTILINE)
_FROM = re.compile(r"^from[ \t]+([\w.]+)[ \t]+import\b", re.MULTILINE)
_FOLDERS = ("", "lib", "src")  # where a module of the project is looked for, beside its own folder first
_STARTS = ("main.py", "boot.py")
_MOST_FILES = 200
_KEPT = frozenset({
    "py", "mpy", "json", "txt", "csv", "html", "css", "js", "bin", "dat", "raw", "bmp", "pbm", "ppm", "png", "jpg", "gif", "ico",
    "wav", "mid", "fnt", "pf", "der", "crt", "xml", "svg", "yaml", "yml", "toml", "ini", "cfg",
})
_LEFTOUT_FOLDERS = frozenset({
    "tests", "test", "docs", "doc", "examples", "example", "typings", "build", "dist", "node_modules", "__pycache__", "venv", "env",
})
_LEFTOUT_NAMES = frozenset({"setup.py", "conftest.py", "noxfile.py", "manifest.py", "package.json"})
_LEFTOUT_MATCHES = ("requirements*.txt", "test_*.py")


def imports(text: str) -> set[str]:
    """The names a file imports at its top level: `a.b` as `a.b`, `from a.b import c` as `a.b`. Read line by line, since a file for
    a board may not parse here."""
    named = {part.strip().partition(" as ")[0].strip() for line in _IMPORT.findall(text) for part in line.split(",")}
    return {name for name in named | set(_FROM.findall(text)) if _is_a_name(name)}


def _is_a_name(name: str) -> bool:
    return name.isascii() and all(part.isidentifier() for part in name.split("."))


def for_a_board(read: Callable[[str], str | None], path: str) -> bool:
    """Whether `path`, or a module of the project it imports, uses a module only a board has. `read`: the text of a project file by
    its path, None when it is not there."""
    seen: set[str] = set()
    left = [path]
    while left:
        current = left.pop(0)
        if current in seen or len(seen) >= _MOST_FILES:
            continue
        seen.add(current)
        for name in imports(read(current) or ""):
            found = _project_module(read, current, name)
            if found is not None:
                left.append(found)
            elif name in MODULES:
                return True
    return False


def goes_on_a_board(files: Iterable[str], path: str, text: str) -> bool:
    """Whether a file of a project that is for a board is of its program, though it says none itself: it is copied there, and uses nothing
    that only the computer has."""
    return any(path == each for each, _place in to_copy(files)) and _OF_THE_COMPUTER.isdisjoint(name.partition(".")[0] for name in imports(text))


def starts_a_board(path: str) -> bool:
    """Whether it is where the program of a board begins: at the top of the project, or of one of its folders."""
    folder, _, name = path.rpartition("/")
    return name in _STARTS and "/" not in folder and not is_beside_the_program(path)


def is_beside_the_program(path: str) -> bool:
    """Whether it is in a folder that does not go on the board: the tests, the examples, a hidden one."""
    return any(part.startswith(".") or part in _LEFTOUT_FOLDERS for part in path.split("/")[:-1])


def made_for_a_board(mine: Collection[str], looked_at: int, *, built: bool = False) -> bool:
    """Whether the project itself is for a board, and not only some of its files, `mine` of the `looked_at`: what the board starts with
    is among them, or a good part. `built`: a build system makes something of it, so that only the first tells."""
    return any(map(starts_a_board, mine)) or (not built and 3 * len(mine) >= looked_at > 0)


def _project_module(read: Callable[[str], str | None], importing: str, name: str) -> str | None:
    """The path of the project's own module `name`: beside the file that imports it, at the top, in `lib/` or in `src/`, as
    `NAME.py` or `NAME/__init__.py`."""
    here = str(pathlib.PurePosixPath(importing).parent)
    wanted = name.replace(".", "/")
    for folder in dict.fromkeys(("" if here == "." else here, *_FOLDERS)):
        for found in (f"{wanted}.py", f"{wanted}/__init__.py"):
            at = f"{folder}/{found}" if folder else found
            if read(at) is not None:
                return at
    return None


def to_copy(files: Iterable[str]) -> list[tuple[str, str]]:
    """Which of the project's files go on the board, and where, sorted by their path in the project."""
    listed = list(files)
    base = _base(listed)
    return sorted((path, _below(path, base)) for path in listed if _goes_on_the_board(path, base))


def _base(files: Iterable[str]) -> str:
    """The folder that holds the `main.py` or `boot.py` nearest the top, at most one folder down; "" for the top."""
    starts = sorted(
        filter(starts_a_board, files),
        key=lambda path: (path.count("/"), path),
    )
    return starts[0].rpartition("/")[0] if starts else ""


def _below(path: str, base: str) -> str:
    """Where `path` goes on the board: its path below the base folder."""
    return path[len(base) + 1 :] if base else path


def _goes_on_the_board(path: str, base: str) -> bool:
    if base and not path.startswith(f"{base}/"):
        return False
    parts = _below(path, base).split("/")
    if pathlib.PurePosixPath(parts[-1]).suffix.lstrip(".") not in _KEPT:
        return False
    if parts[-1].startswith(".") or is_beside_the_program(path):
        return False
    return not (len(parts) == 1 and _is_no_part_of_the_program(parts[0]))


def _is_no_part_of_the_program(name: str) -> bool:
    """What lies at the top of the base and is made for the computer: a setup, the tests, the requirements."""
    return name in _LEFTOUT_NAMES or any(fnmatch.fnmatch(name, pattern) for pattern in _LEFTOUT_MATCHES)
