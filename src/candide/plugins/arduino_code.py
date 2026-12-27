"""How the C++ files beside a sketch, or of a library of Arduino, are compiled, told to clangd: without it, it finds no Arduino.h.
arduino-cli says it, of the copies of them it makes. The .ino files are for the Arduino language server (arduino_lang)."""

from __future__ import annotations

import contextlib
import json
import logging
import pathlib
import re
import subprocess
import tempfile
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager

from candide.core.core import Core
from candide.core.files import is_own_file, write_atomic
from candide.core.workspace import CompileCommands
from candide.plugins.arduino_sketch import FILE

_log = logging.getLogger(__name__)
_FILE = "compile_commands.json"
_CODE = (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp")
_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include\b.*", re.MULTILINE)
_SECONDS = 180  # it looks for the libraries first, which is slow for the large ones of an ESP32


class SketchCode:
    def __init__(
        self, core: Core, sketch: Callable[[], AbstractContextManager[pathlib.Path]], program: Callable[[], str], words: Callable[[], list[str]] = list
    ):
        """`program` is arduino-cli when it may be asked, else ""; `sketch` is the folder to give it; `words` are what else it
        needs for the example of a library: the board and the library itself."""
        self._core, self._sketch, self._program, self._words = core, sketch, program, words
        self._root = core.workspace.root
        self._lock = threading.Lock()
        self._wanted = self._stopped = False
        self._thread: threading.Thread | None = None
        self._asked = None  # arduino-cli, while it answers
        self._known: list[tuple[str, list[str]]] = []  # what the last answer was for
        # Kept as long as the project is open: the options of some boards are in files arduino-cli writes there.
        self._made = tempfile.TemporaryDirectory(prefix="candide-arduino-", ignore_cleanup_errors=True)
        self._unwatch = core.workspace.observe(self._files_changed)

    def stop(self) -> None:
        self._unwatch()
        with self._lock:
            self._stopped, thread, asked = True, self._thread, self._asked
        if asked is not None:
            asked.cancel()
        if thread is not None:
            thread.join()
        self._made.cleanup()

    def look_again(self) -> None:
        """After a build: a library or the board's compiler may have come."""
        self._known = []
        self.look()

    def look(self) -> None:
        """Ask on a thread of its own when the files are others or include others; asked while it looks, it looks once more."""
        with self._lock:
            self._wanted = not self._stopped
            if self._wanted and self._thread is None:
                self._thread = threading.Thread(target=self._run, name="candide-arduino", daemon=True)
                self._thread.start()

    def _files_changed(self, paths: set[str]) -> None:
        if any(path == FILE or path.endswith(f"/{FILE}") or (path.endswith((".ino", *_CODE)) and not path.startswith("build/")) for path in paths):
            self.look()

    def _run(self) -> None:
        while self._takes():
            try:
                self._tell(self._found())
            except Exception:
                _log.exception("how a sketch's files are compiled is not known")

    def _takes(self) -> bool:
        with self._lock:
            takes, self._wanted = self._wanted and not self._stopped, False
            if not takes:
                self._thread = None
            return takes

    def _found(self) -> list[dict]:
        files = [path for path in self._core.workspace.files() if path == FILE or path.endswith((".ino", *_CODE))]
        program = self._program() if any(path.endswith(_CODE) for path in files) else ""
        asked = [(path, self._what_matters(path)) for path in files]
        if not program or asked == self._known:
            return []
        self._known = asked
        built = pathlib.Path(self._made.name).resolve() / "built"
        (built / _FILE).unlink(missing_ok=True)
        with self._sketch() as sketch:
            self._ask([program, "compile", "--only-compilation-database", "--no-color", *self._words(), "--build-path", str(built), str(sketch)])
        with contextlib.suppress(OSError, UnicodeDecodeError):  # it writes none for a board it does not have
            home = sketch if sketch.is_relative_to(self._root) else self._root  # the example of a library, or the project's copy
            return own_commands((built / _FILE).read_text(encoding="utf-8"), built / "sketch", self._root, home)
        return []

    def _what_matters(self, path: str) -> list[str]:
        text = (self._core.runner.read_text(self._root / path) or "") if is_own_file(self._root, path) else ""
        return [text] if path == FILE else _INCLUDE.findall(text)

    def _ask(self, argv: list[str]) -> None:
        """Not from the project's folder, where some versions of arduino-cli read a configuration."""
        with self._lock:
            if self._stopped:
                return
            self._asked = handle = self._core.runner.run(argv, pathlib.Path.home(), lambda _line: None)
        try:
            handle.wait(_SECONDS)
        except subprocess.TimeoutExpired:
            handle.cancel()
        finally:
            with self._lock:
                self._asked = None

    def _tell(self, commands: list[dict]) -> None:
        """What was known is kept when nothing is said: a header that is missing for now changes nothing for the other files.
        clangd sees by itself that the file is another one."""
        if not commands:
            return
        folder = pathlib.Path(self._made.name) / "said"
        folder.mkdir(exist_ok=True)
        write_atomic(folder / _FILE, json.dumps(commands))
        now = CompileCommands(folder, tuple(sorted({each["arguments"][0] for each in commands})))
        if now != self._core.compile_commands:
            self._core.compile_commands = now
            self._core.post(self._start_clangd_again)

    def _start_clangd_again(self) -> None:
        self._core.workspace.set_active_build(self._core.workspace.active_build)


def own_commands(text: str, copied: pathlib.Path, root: pathlib.Path, home: pathlib.Path) -> list[dict]:
    """Those of the project's own files, by their real paths; `copied` is where arduino-cli has put its copies of the sketch, whose folder is `home`."""
    try:
        said = json.loads(text)
        found = [_own_command(each["file"], each["arguments"], copied, root, home) for each in said]
    except (ValueError, KeyError, TypeError, RecursionError):
        return []
    return [each for each in found if each is not None]


def _own_command(file: str, arguments: list[str], copied: pathlib.Path, root: pathlib.Path, home: pathlib.Path) -> dict | None:
    with contextlib.suppress(ValueError):
        real = pathlib.Path(file)  # what a library compiles has its own path; what a sketch does, that of a copy
        path = (home / real.relative_to(copied) if real.is_relative_to(copied) else real).relative_to(root).as_posix()
        if is_own_file(root, path) and (root / path).is_file() and isinstance(arguments, list) and arguments:
            own = str(root / path)
            words = [own if word == file else word for before, word in zip(["", *arguments], arguments) if "-o" not in (before, word)]
            return {"directory": str(root), "file": own, "arguments": words}
    return None
