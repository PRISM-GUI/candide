"""What arduino-cli can install for a sketch: its libraries, their examples, and the compiler of its board."""

from __future__ import annotations

import threading
from collections.abc import Callable

from candide.plugins.arduino_catalog import Example, Lack, Library, catalog, examples, installed, is_name, lacks, with_choices
from candide.plugins.arduino_sketch import ArduinoError, Board
from candide.plugins.meson_jobs import RunResult

_SEARCH = ["lib", "search", "--json", "--omit-releases-details", ""]


class Shelf:
    """`ask` answers what arduino-cli says, "" when it does not; `run` runs it where the user sees it."""

    def __init__(self, ask: Callable[[list[str]], str], run: Callable[[list[str]], RunResult], board: Callable[[], Board]):
        self._ask, self._run, self._board = ask, run, board
        self._catalog = ""  # as arduino-cli said it: it is the same for the whole session
        self._reading = threading.Lock()
        self._lack = Lack()

    def built(self, lines: tuple[str, ...]) -> None:
        self._lack = lacks(lines)

    def lacking(self) -> Lack:
        """What the last build of the sketch failed without: a board's compiler, or a header with the libraries that may have it."""
        return with_choices(self._lack, self.libraries()) if self._lack.header else self._lack

    def libraries(self) -> list[Library]:
        """Arduino's catalogue of libraries, those that many others need first."""
        with self._reading:
            self._catalog = self._catalog or self._ask(_SEARCH)
        if not self._catalog:
            raise ArduinoError("arduino-cli does not say which libraries there are: is the network there?")
        return catalog(self._catalog, installed(self._ask(["lib", "list", "--json"])))

    def install_library(self, name: str) -> RunResult:
        """Install a library of Arduino's catalogue for the user's sketches, with those it needs."""
        if not is_name(name) or all(library.name != name for library in self.libraries()):
            raise ArduinoError(f"Arduino's catalogue has no library named {name!r}")
        return self._run(["lib", "install", "--no-color", name])

    def install_compiler(self) -> RunResult:
        """Install what builds for the sketch's board: some hundred megabytes."""
        return self._run(["core", "install", "--no-color", self._board().platform])

    def examples(self) -> list[Example]:
        """The example sketches of the installed libraries that fit the board."""
        return examples(self._ask(["lib", "examples", "--json", "--fqbn", self._board().fqbn]))
