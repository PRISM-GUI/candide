"""What a sketch asks of the user: its board, the example of a library that is built, and the libraries and the compiler it
lacks, one click each."""

from __future__ import annotations

import functools
import pathlib
from collections.abc import Callable

from candide.core.build_system import build_systems
from candide.plugins.arduino_catalog import Lack, Library
from candide.plugins.arduino_sketch import NoBoard
from candide.ui.offers import Offer

LACKS = "arduino.lacks"
SYSTEM = "arduino"
_WHICH = {
    SYSTEM: "Which board is the sketch for?", "fpga": "Which board is the design for?", "platformio": "Which environment is built from now on?",
}
_WHICH_SKETCH = "Which example is built and loaded from now on?"
_BUILDS = ("arduino.build", "arduino.load")
_NO_LIBRARY = "Arduino's catalogue has no library for it"



class ArduinoSide:
    """Logic thread. Held by the window."""

    def __init__(self, window):
        self.w = window

    def done(self, name: str, future, again: Callable[[], object]) -> bool:
        """After one of the user's commands: whether what it lacks was asked for."""
        if name not in _BUILDS or future.cancelled():
            return False
        self.w._offers.withdraw(LACKS)
        if isinstance(future.exception(), NoBoard):
            self.w.status.value = _WHICH[SYSTEM]
            self.choose_board(again)
            return True
        if future.exception() is None and future.result().exit_code not in (0, None) and not future.result().cancelled:
            self._ask("arduino.lacking", lambda lack: self._offer(lack, again))
        return False

    @property
    def chosen_for(self) -> str | None:
        """The build system whose board is chosen in a list."""
        return next((name for name in build_systems(self.w.core) if name in _WHICH), None)

    def choose_board(self, then: Callable[[], object] = lambda: None) -> None:
        def offer(there: dict[str, str]) -> None:
            boards = {f"{title}  {name}": name for name, title in there.items()}
            self.w._choose(list(boards), lambda row: self._then(f"{system}.use_board", then, board=boards[row]), title)

        system = self.chosen_for
        title = _WHICH[system]
        self._ask(f"{system}.boards", offer)

    def _show_pins(self, said: str) -> None:
        self.w._open(self.w.core.commands.run("fpga.pins_file"), focus=True)
        self.w.status.value = said

    def choose_library(self) -> None:
        self.w.status.value = "Reading Arduino's catalogue of libraries\u2026"
        self._ask("arduino.libraries", lambda libraries: self._pick(libraries, "Install a library for your sketches"))

    def choose_sketch(self) -> None:
        """A library's examples are its sketches: which one is built and loaded from now on."""
        def offer(found: list[str]) -> None:
            paths = {str(pathlib.PurePosixPath(path).parent.relative_to("examples")): path for path in found}
            self.w._choose(list(paths), lambda name: self._choose_at(paths[name]), _WHICH_SKETCH)

        self._ask("arduino.sketches", offer)

    def _choose_at(self, path: str) -> None:
        self._then("arduino.use_sketch", functools.partial(self._said, path), path=path)

    def _said(self, path: str) -> None:
        self.w.status.value = f"{pathlib.PurePosixPath(path).stem} is what is built and loaded from now on"

    def choose_example(self) -> None:
        def offer(found: list) -> None:
            rows = {f"{each.name}  {each.library}": each for each in found}
            self.w._choose(list(rows), lambda row: self._open_example(rows[row]), "Open an example", "No installed library has an example for this board")

        self._ask("arduino.examples", offer)

    def _open_example(self, example) -> None:
        self.w._open_saying(str(example.folder / f"{example.name}.ino"), f"An example of {example.library}: copy what you need into your sketch")

    def _offer(self, lack: Lack, again: Callable[[], object]) -> None:
        if lack.platform:
            text, button = f"The compiler for this board ({lack.platform}) is not installed yet: it is some hundred megabytes.", "Install and build"
            act = functools.partial(self._then, "arduino.install_compiler", again)
        elif lack.sure:
            library = lack.libraries[0]
            text, button = f"{lack.header} comes with the library {library.name}{f', by {library.author}' if library.author else ''}.", "Install and build"
            act = functools.partial(self._install, library, again)
        elif lack.libraries:
            text, button = f"{lack.header} is in no library installed here: {len(lack.libraries)} of Arduino's catalogue may have it.", "Choose one\u2026"
            act = functools.partial(self._pick, lack.libraries, f"Which library has {lack.header}?", again)
        else:
            return
        self.w._offers.make(Offer(LACKS, text, button, act, "Not now", kept=False, first=True))

    def _pick(self, libraries, title: str, then: Callable[[], object] = lambda: None) -> None:
        rows = {str(library): library for library in libraries}
        self.w.status.value = ""
        self.w._choose(list(rows), lambda row: self._install(rows[row], then), title, _NO_LIBRARY)

    def _install(self, library: Library, then: Callable[[], object]) -> None:
        self._then("arduino.install_library", then, name=library.name)

    def _then(self, command: str, then: Callable[[], object], **args) -> None:
        """Runs one of our commands, then, when it went well, what the user had asked for."""
        self.w._offers.withdraw(LACKS)
        future = self.w._run_command(command, worker=self.w.core.builder, **args)

        def landed() -> None:
            if not future.cancelled() and future.exception() is None and getattr(future.result(), "exit_code", 0) == 0:
                if command == "fpga.use_board":
                    self._show_pins(future.result())
                then()

        if future is not None:
            future.add_done_callback(lambda _done: self.w._post(landed))

    def _ask(self, command: str, land: Callable[[object], None]) -> None:
        future = self.w._runner.submit(self.w.core.commands.run, command)

        def landed() -> None:
            if self.w._closed or future.cancelled():
                return
            if (error := future.exception()) is not None:
                self.w.status.value = str(error)
            else:
                land(future.result())

        future.add_done_callback(lambda _done: self.w._post(landed))
