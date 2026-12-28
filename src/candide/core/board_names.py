"""The names of a MicroPython board's modules, which the editor needs to read a file for the board as the board reads it: the type
stubs of the kind of board, got from PyPI in one click, and which of the language server's answers are worth telling the user."""

from __future__ import annotations

import ast
import functools
import pathlib
import re
from collections.abc import Callable, Iterable

from candide.core import tools
from candide.core.micropython import MODULES, STUBS

# The modules a board has that tell nothing of it alone, which the stubs may not have either.
_ON_THE_BOARD = frozenset({
    "micropython", "network", "bluetooth", "neopixel", "dht", "onewire", "ds18x20", "ntptime", "espnow", "aioble", "mip", "umqtt", "urequests",
})
# The names a board's program uses without importing them, in a function its decorator turns into machine code.
_OF_THE_CHIP = frozenset({"ptr8", "ptr16", "ptr32", "ptr", "const"})
_UNDEFINED = "reportUndefinedVariable"
_NOT_DEFINED = '"micropython" is not defined'
_UNRESOLVED = re.compile(r'^Import "([^"]+)" could not be resolved')
_NAME = re.compile(r'"([^"]+)"')


class BoardNames:
    """What the editor knows of the names of the project's board's modules; any thread. `is_for_board` is the plugin's answer to
    whether a file is for the board; `stubs` the folder to read the board's modules in, None without one; `folders` those of the
    project where the board finds the modules it imports; `are_known` whether the editor has the names, by the stubs or by the
    project's own settings. Its observers are called on the thread that changes it."""

    def __init__(self) -> None:
        self._is_for_board: Callable[[str], bool] = lambda _path: False
        self._stubs: pathlib.Path | None = None
        self._folders: tuple[pathlib.Path, ...] = ()
        self._are_known = self._there = False
        self._observers: list[Callable[[], None]] = []

    @property
    def stubs(self) -> pathlib.Path | None:
        return self._stubs

    @property
    def is_for_board(self) -> Callable[[str], bool]:
        return self._is_for_board

    @property
    def there(self) -> bool:
        """Whether a plugin said the project is for a board."""
        return self._there

    @property
    def folders(self) -> tuple[pathlib.Path, ...]:
        return self._folders

    @property
    def are_known(self) -> bool:
        return self._are_known

    def say(
        self, is_for_board: Callable[[str], bool], stubs: pathlib.Path | None, folders: Iterable[pathlib.Path] = (), *, has_its_own: bool = False,
    ) -> None:
        self._tell(True, is_for_board, stubs, tuple(folders), stubs is not None or has_its_own)

    def forget(self) -> None:
        """The project is for no board any more."""
        self._tell(False, lambda _path: False, None, (), False)

    def _tell(
        self, there: bool, is_for_board: Callable[[str], bool], stubs: pathlib.Path | None, folders: tuple[pathlib.Path, ...], are_known: bool,
    ) -> None:
        changed = (there, stubs, folders) != (self._there, self._stubs, self._folders)
        self._there, self._is_for_board, self._stubs, self._folders, self._are_known = there, is_for_board, stubs, folders, are_known
        if changed:
            for observer in list(self._observers):
                observer()

    def observe(self, changed: Callable[[], None]) -> Callable[[], None]:
        self._observers.append(changed)
        return lambda: self._observers.remove(changed) if changed in self._observers else None


def stubs_folder(kind: str) -> pathlib.Path:
    """Where the stubs of a kind of board lie: beside the environment of Candide's tools, outside it."""
    return tools.tools_dir().parent / "stubs" / STUBS[kind]


def has_stubs(kind: str) -> bool:
    """Whether the stubs of that kind are there, whole."""
    folder = stubs_folder(kind)
    return (folder / "stdlib" / "VERSIONS").is_file() and (folder / "machine.pyi").is_file()


def is_worth_telling(code: str, message: str, line: int, text: str, *, for_board: bool, with_stubs: bool) -> bool:
    """Whether the editor tells the user a problem of a file: its rule `code`, what the server `message` says of it, and the 0-based
    `line` of the file's `text`. A board's own names are no mistake; and a file is not judged by the names of the other kind of
    machine it is for."""
    if not for_board:
        return not with_stubs or _is_quiet(code)
    if message == _NOT_DEFINED or _is_an_import_of_the_board(message):
        return False
    if code == _UNDEFINED and _in_asm_pio(line, text):
        return False
    if with_stubs:
        return True
    return _is_quiet(code) and not (code == _UNDEFINED and not _OF_THE_CHIP.isdisjoint(_NAME.findall(message)))


def _is_quiet(code: str) -> bool:
    """Whether it is a problem of the syntax, which carries no rule of its own, or a name that is not defined."""
    return not code.startswith("report") or code == _UNDEFINED


def _is_an_import_of_the_board(message: str) -> bool:
    found = _UNRESOLVED.match(message)
    return found is not None and found[1].partition(".")[0] in MODULES | _ON_THE_BOARD


def _in_asm_pio(line: int, text: str) -> bool:
    return line in _asm_pio_lines(text)


@functools.lru_cache(maxsize=8)
def _asm_pio_lines(text: str) -> frozenset[int]:
    """The 0-based lines of each function decorated with `asm_pio`, its decorators and its body; none when the text does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return frozenset()
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(_is_asm_pio(each) for each in node.decorator_list):
            lines.update(range(_first_line(node) - 1, node.end_lineno or node.lineno))
    return frozenset(lines)


def _is_asm_pio(decorator: ast.expr) -> bool:
    named = decorator.func if isinstance(decorator, ast.Call) else decorator
    return (isinstance(named, ast.Attribute) and named.attr == "asm_pio") or (isinstance(named, ast.Name) and named.id == "asm_pio")


def _first_line(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """Its own line, 1-based, or that of its first decorator."""
    return min([node.lineno, *(each.lineno for each in node.decorator_list)])
