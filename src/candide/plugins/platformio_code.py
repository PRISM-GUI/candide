"""How a PlatformIO project's files are compiled, told to clangd: after a build pio says it in a compile_commands.json,
which is moved out of the project: its compilers are run by clangd, and a project could bring a list of its own."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import subprocess
from collections.abc import Callable

from candide.core.compile_flags import entry_words
from candide.core.files import read_regular, write_bytes_atomic
from candide.core.imports import CPP_SUFFIXES
from candide.core.trust import Trust, user_state
from candide.core.workspace import CompileCommands

_LOG = logging.getLogger(__name__)
_COMMANDS = "compile_commands.json"
_SECONDS = 60  # pio takes a second after a build; one that takes longer is stopped
_MOST_BYTES = 20_000_000  # of compile_commands.json, with the framework's and the libraries' files too


class PlatformioCode:
    """Asks pio how the files are compiled after a build that went well, and tells clangd. The list pio writes at the
    root is moved into Candide's own folder; a compile_commands.json of the user's own is never touched."""

    def __init__(self, core, compiledb: Callable[[], list[str]], settings: Callable[[], str]):
        self._core = core
        self._compiledb = compiledb  # pio run --environment NAME --target compiledb
        self._settings = settings  # what platformio.ini says, with the files it names
        self._root = core.workspace.root
        self._kept = user_state() / "platformio" / hashlib.sha256(os.fsencode(self._root)).hexdigest()[:32]
        self._known: tuple[str, list[str]] | None = None  # what the last ask was for
        if Trust().trusts(self._root):
            self._use_kept()

    def after_build(self) -> None:
        """After a build that went well: ask pio how the files are compiled, when platformio.ini or the C/C++ files changed."""
        if (self._root / _COMMANDS).exists():
            return  # the user's own: clangd reads it where it is, and it is left alone
        said = self._settings()
        now = said, self._files()
        if now == self._known:
            return
        if not self._ask():
            return  # a failure changes nothing; it is only logged
        self._known = now
        written = self._root / _COMMANDS
        if not written.is_file():
            return  # pio ended well but wrote no list
        self._kept.mkdir(parents=True, exist_ok=True)
        write_bytes_atomic(self._kept / _COMMANDS, read_regular(written, _MOST_BYTES, allow_symlink=False), 0o600)
        written.unlink()
        self._tell(self._kept)

    def _files(self) -> list[str]:
        """The project's C and C++ files, as the workspace lists them."""
        return [path for path in self._core.workspace.files() if pathlib.PurePath(path).suffix.lower() in CPP_SUFFIXES]

    def _ask(self) -> bool:
        """Run pio for the list, in the project's folder, not shown; True when it ended well. A failure is only logged."""
        try:
            handle = self._core.runner.run(self._compiledb(), self._root, lambda _line: None)
            code = handle.wait(_SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel()
            _LOG.info("pio --target compiledb took more than %s seconds: stopped", _SECONDS)
            return False
        except Exception as error:  # pio not found, or the environment refused
            _LOG.info("pio --target compiledb did not run: %s", error)
            return False
        if code != 0:
            _LOG.info("pio --target compiledb failed: exit code %s", code)
            return False
        return True

    def _use_kept(self) -> None:
        """The list a last visit left, used at once when the project is opened again."""
        told = _read_commands(self._kept)
        if told is not None:
            self._core.compile_commands = told

    def _tell(self, folder: pathlib.Path) -> None:
        """Tell clangd how the files are compiled, and start it again so that it reads the list."""
        told = _read_commands(folder)
        if told is None or told == self._core.compile_commands:
            return
        self._core.compile_commands = told
        self._core.post(self._start_clangd_again)

    def _start_clangd_again(self) -> None:
        self._core.workspace.set_active_build(self._core.workspace.active_build)


def _read_commands(folder: pathlib.Path) -> CompileCommands | None:
    """How the files are compiled, from the list in `folder`; None when it is not there, broken, or of another shape.
    A compiler is named only when its path is absolute: clangd runs it."""
    try:
        listed = json.loads(read_regular(folder / _COMMANDS, _MOST_BYTES, allow_symlink=False).decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(listed, list) or not listed or not all(_is_an_entry(each) for each in listed):
        return None
    try:
        firsts = [entry_words(each)[0] for each in listed]
    except (ValueError, IndexError):
        return None
    named = {first for first in firsts if pathlib.PurePath(first).is_absolute()}
    return CompileCommands(folder, tuple(sorted(named)))


def _is_an_entry(each: object) -> bool:
    """A dict with the command of a file as pio writes it, or with its arguments."""
    if not isinstance(each, dict):
        return False
    command, arguments = each.get("command"), each.get("arguments")
    return isinstance(command, str) or (isinstance(arguments, list) and all(isinstance(word, str) for word in arguments))
