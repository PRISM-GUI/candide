"""The code of Arduino sketches: arduino-language-server, which asks arduino-cli what a sketch becomes, and clangd about that
(https://github.com/arduino/arduino-language-server). It is started for the board of sketch.yaml."""

from __future__ import annotations

import contextlib
import os
import pathlib
import sys
from functools import partial

from candide.core import server_choice
from candide.core.core import Core
from candide.core.documents import Document
from candide.core.tools import tools_dir
from candide.core.workspace import BuildFolder
from candide.plugins.arduino_sketch import FILE, ArduinoError, cli, is_library, main_file, said_board
from candide.plugins.lsp_language import CannotStart, LspLanguage, Spec

_CONFIGURATION = "arduino-cli.yaml"


def activate(core: Core):
    language = LspLanguage(core, Spec("arduino", arguments=partial(_arguments, core), follows_build=False))
    sketch = _Sketch(core, language)

    def stop() -> None:
        sketch.stop()
        language.stop()

    return stop


def _arguments(core: Core, _folder: BuildFolder | None) -> list[str]:
    root = core.workspace.root
    main = main_file(root)
    if main is None and is_library(root):
        raise CannotStart("Candide has no completion yet in the examples of a library")
    if main is None or main.stem != root.name:
        raise CannotStart("The Arduino language server needs the folder of the sketch, named as its .ino file")
    if not (board := _board(core)):
        raise CannotStart("No completion yet: Build > Board\u2026 says which board the sketch is for")
    if not (program := cli(root)):
        raise CannotStart("The Arduino language server needs arduino-cli: File > Set Up Tools says how to get it")
    if _lacks_compiler(board):
        raise CannotStart(f"No completion yet: the board's compiler is not installed (arduino-cli core install {':'.join(board.split(':')[:2])})")
    cpp = core.languages.get("cpp")
    clangd = next((server for server in (cpp.servers if cpp else ()) if server.name == "clangd"), None)
    if clangd is None or not server_choice.installed(clangd):
        raise CannotStart("The Arduino language server needs clangd: Install Language Server gets it, in a C++ file")
    return ["-fqbn", board, "-cli", program, "-cli-config", str(_configuration()), "-clangd", server_choice.command(clangd)[0]]


def _board(core: Core) -> str:
    with contextlib.suppress(ArduinoError):
        if (board := said_board(core.runner.read_text(core.workspace.root / FILE) or "")) is not None:
            return board.fqbn
    return ""


def _arduino_folder() -> pathlib.Path:
    folders = {"darwin": "~/Library/Arduino15", "win32": "~/AppData/Local/Arduino15"}
    return pathlib.Path(folders.get(sys.platform, "~/.arduino15")).expanduser()


def _own_configuration() -> pathlib.Path | None:
    own = pathlib.Path(os.environ.get("ARDUINO_CONFIG_FILE") or _arduino_folder() / _CONFIGURATION)
    return own if own.is_file() else None


def _lacks_compiler(board: str) -> bool:
    """Without it the server stops at once and does not say why. False when it is not known: a configuration of the user's
    may name other folders, and a compiler may stand in the sketchbook."""
    maker, chips = board.split(":")[:2]
    sketchbook = pathlib.Path("~/Arduino" if sys.platform == "linux" else "~/Documents/Arduino").expanduser() / "hardware"
    if _own_configuration() is not None or "ARDUINO_DIRECTORIES_USER" in os.environ or (sketchbook / maker).exists():
        return False
    data = pathlib.Path(os.environ.get("ARDUINO_DIRECTORIES_DATA") or _arduino_folder())
    return not any((data / "packages" / maker / "hardware" / chips).glob("*/"))


def _configuration() -> pathlib.Path:
    """arduino-cli's own, where it looks for it; the server wants the name of a file, so an empty one when there is none."""
    if (own := _own_configuration()) is not None:
        return own
    empty = tools_dir().parent / _CONFIGURATION
    empty.parent.mkdir(parents=True, exist_ok=True)
    empty.touch()
    return empty


class _Sketch:
    """The server knows only the files it was given, and those of a sketch are one program: they are open as soon as one is."""

    def __init__(self, core: Core, language: LspLanguage):
        self._core, self._language = core, language
        self._open: set[str] = set()
        self._board = _board(core)
        self._unsubscribe = [core.documents.observe(self._document_event), core.workspace.observe(self._files_changed)]

    def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        for path in self._open:
            self._core.documents.release(path)

    def _document_event(self, event: str, document: Document | None) -> None:
        """One the user closed is opened again: another file may lead to it."""
        if document is None or not self._is_part(document.path):
            return
        if event == "close":
            self._open.discard(document.path)
        if event in ("open", "close"):
            self._open_all()

    def _is_part(self, path: str) -> bool:
        return path.endswith(".ino") and "/" not in path

    def _open_all(self) -> None:
        for path in sorted({file.name for file in self._core.workspace.root.glob("*.ino")} - self._open):
            self._open.add(path)
            with contextlib.suppress(OSError, ValueError):
                self._core.documents.open(path, lease=True)

    def _files_changed(self, paths: set[str]) -> None:
        if self._open and any(map(self._is_part, paths)):
            self._open_all()
        if FILE in paths and (board := _board(self._core)) != self._board:
            self._board = board
            self._language.restart()
