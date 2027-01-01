"""The command that compiles a file of the project; for a header, which nothing compiles, that of a file that includes it."""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import threading
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from candide.core.compile_flags import entry_words, is_msvc, read_by_clang, split_command, without_outputs
from candide.plugins.guessed_command import guessed

if TYPE_CHECKING:
    from collections.abc import Callable

    from candide.core.core import Core

Users = Mapping[str, list[str]]  # file -> those that include it
_ASK_SECONDS = 10.0
_FEATURE = re.compile(r"^#define (_(?:POSIX|UNIX98|XOPEN|GNU|BSD|REENT)\w*) (\w*)$", re.MULTILINE)
_LIST = "compile_commands.json"
_BUILT_IN = re.compile(r"_?build|cmake-build|out$", re.IGNORECASE)
SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++")


def commands_file(core: Core) -> pathlib.Path:
    """Any thread, at once: what look_for_left found is kept."""
    build, root = core.workspace.active_build, core.workspace.root
    if build is not None and build.compile_commands is not None:
        return build.compile_commands
    there = root / _LIST
    return there if build is not None or core.commands_left is None or there.is_file() else core.commands_left


def look_for_left(core: Core) -> None:
    """On a worker: it looks through the folders of the project."""
    root = core.workspace.root
    there = core.workspace.active_build is not None or (root / _LIST).is_file()
    core.commands_left = None if there else left_by_a_build(root, core.workspace.files())


def left_by_a_build(root: pathlib.Path, files: Iterable[str]) -> pathlib.Path | None:
    """The newest list in a build folder that no build system of Candide's made: of a script, or of a part of the project."""
    parts = {pathlib.PurePosixPath(*pathlib.PurePosixPath(file).parts[:depth]) for file in files if file.endswith(SOURCES) for depth in range(4)}
    homes = {root / part for part in parts if str(part) not in files}
    found = [folder / _LIST for home in homes for folder in _build_folders(home) if (folder / _LIST).is_file()]
    return max(found, key=lambda each: each.stat().st_mtime, default=None)


def _build_folders(home: pathlib.Path) -> list[pathlib.Path]:
    try:
        with os.scandir(home) as entries:
            return [home / each.name for each in entries if _BUILT_IN.match(each.name) and each.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def read_entries(core: Core) -> dict[str, dict]:
    """Each compiled file of the project with its command; of a file that several targets compile, the first. ValueError
    when there is no such list."""
    root = core.workspace.root
    return {whole.relative_to(root).as_posix(): entry for whole, entry in read_all_entries(core).items() if whole.is_relative_to(root)}


def read_all_entries(core: Core) -> dict[pathlib.Path, dict]:
    """With the files outside the project, as those of an SDK, by their real path."""
    listed = json.loads(core.runner.read_text(commands_file(core)) or "")
    entries: dict[pathlib.Path, dict] = {}
    for entry in listed if isinstance(listed, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str) and isinstance(entry.get("directory"), str):
            entries.setdefault(pathlib.Path(os.path.realpath(os.path.join(entry["directory"], entry["file"]))), entry)
    return entries


def users_of(uses: Iterable[tuple[str, str]]) -> Users:
    users: dict[str, list[str]] = {}
    for user, used in uses:
        users.setdefault(used, []).append(user)
    return users


def nearest_compiled(path: str, entries: Mapping[str, dict], users: Users) -> str | None:
    """The nearest compiled file that includes `path`; one of the same name first."""
    seen, level = {path}, [path]
    while level:
        if compiled := sorted(one for one in level if one in entries):
            stem = pathlib.PurePath(path).stem
            return next((one for one in compiled if pathlib.PurePath(one).stem == stem), compiled[0])
        level = [user for user in dict.fromkeys(user for one in level for user in users.get(one, ())) if user not in seen]
        seen.update(level)
    return None


def as_told(entry: dict) -> dict:
    """As clangd takes a command."""
    return {"workingDirectory": entry["directory"], "compilationCommand": entry_words(entry)}


def for_header(root: pathlib.Path, header: str, entry: dict) -> dict:
    """As clangd takes a command: `entry`, made to compile `header` instead of its own file."""
    folder, source = entry["directory"], os.path.realpath(os.path.join(entry["directory"], entry["file"]))
    compiler, flags = split_command(entry_words(entry))
    kept = [flag for flag in without_outputs(flags) if flag.startswith("-") or os.path.realpath(os.path.join(folder, flag)) != source]
    is_c = source.endswith(".c")
    if is_msvc(compiler):
        language = ["/TC" if is_c else "/TP"]
    else:
        language = ["-x", ("c" if is_c else "c++") + ("" if header.endswith(SOURCES) else "-header")]
    return {"workingDirectory": folder, "compilationCommand": [compiler, *kept, *language, str(root / header)]}


def said_features(compiler: str) -> list[str]:
    """The flags for the features of the C library that this compiler turns on by itself, as one built for threads does.
    clangd asks a compiler where its headers are, not what it defines."""
    try:
        asked = subprocess.run(
            [compiler, "-dM", "-E", "-x", "c++", "-"], input="", capture_output=True, encoding="utf-8", errors="replace", timeout=_ASK_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [f"-D{name}={value}" for name, value in _FEATURE.findall(asked.stdout)]


def _stamp(file: pathlib.Path) -> tuple[pathlib.Path, int] | None:
    try:
        return file, file.stat().st_mtime_ns
    except OSError:
        return None


def _is_refused(entry: dict) -> bool:
    flags = entry_words(entry)
    return read_by_clang(flags) != flags


class FileCommands:
    """Tells clangd how to compile the open files it is wrong about.

    - A header: by itself it borrows the command of a file with a similar name, which may be another target's. The header
      then shows errors that no build has.
    - A file whose compiler defines more than clang does.
    - Each file whose command clang refuses, open or not: what the project defines and uses is read from all of them.
    - One of a project whose build compiles nothing, or not yet: clangd would find none of its headers.

    `tell`, called from any thread, is given commands by the whole path of their file. `may_ask`: the compilers that may be
    run to ask them. `relisted`, called from a thread of its own: the list of commands is another than the last time it was read."""

    def __init__(self, core: Core, tell: Callable[[dict[str, dict]], None], may_ask: Callable[[], Iterable[str]] = tuple,
                 relisted: Callable[[], None] = lambda: None):
        self._core, self._tell, self._may_ask = core, tell, may_ask
        if core.host is not None:  # an agent's copy: no window waits for it, and no worker looks later
            look_for_left(core)
        self._relisted, self._list = relisted, _stamp(commands_file(core))
        self._lock = threading.Lock()  # a caller and the worker both read and tell: what is read below changes with what was told
        self._features: dict[str, list[str]] = {}  # by the real path of a compiler
        self._open: set[str] = set()
        self._told: dict[str, dict] = {}
        self._entries: dict[str, dict] = {}
        self._refused: dict[str, dict] = {}  # those of them that clang takes only when told otherwise
        self._was_read = False
        self._users: Users = {}
        self._worker: ThreadPoolExecutor | None = None  # once there is a header
        self._unsubscribe: list[Callable[[], None]] = []

    def opened(self, path: str) -> None:
        with self._lock:
            self._open.add(path)
        self._start()
        self.look_again()
        self._say()

    def closed(self, path: str) -> None:
        with self._lock:
            self._open.discard(path)

    def of_open(self) -> dict[str, dict]:
        """For a server that starts: it was told nothing."""
        with self._lock:
            self._told = self._commands()
            return dict(self._told)

    def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        if self._worker is not None:
            self._worker.shutdown(wait=True, cancel_futures=True)

    def _start(self) -> None:
        core = self._core
        if self._worker is not None or core.module_map is None or core.host is not None:  # an agent's copy: not read whole for this
            return
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-headers")
        self._unsubscribe = [core.module_map.observe(self._read_soon), core.workspace.observe_model(self._read_soon)]
        self._read_soon()

    def look_again(self) -> None:
        """A script, or an agent in a shell, may have made a list since."""
        if self._worker is not None:
            self._submit(self._read_if_another)

    def _read_if_another(self) -> None:
        look_for_left(self._core)
        if _stamp(commands_file(self._core)) != self._list:
            self._read()

    def _read_soon(self) -> None:
        self._submit(self._read)

    def _submit(self, work: Callable[[], None]) -> None:
        try:
            self._worker.submit(work)
        except RuntimeError:
            return  # stopped

    def _read(self) -> None:
        look_for_left(self._core)
        before, self._list = self._list, _stamp(commands_file(self._core))
        try:
            entries = read_entries(self._core)
        except ValueError:
            entries = {}
        refused = {path: entry for path, entry in entries.items() if _is_refused(entry)}
        users = users_of(self._core.module_map.uses())
        features = dict(self._features)
        for compiler in self._may_ask():
            if (real := os.path.realpath(compiler)) not in features:
                features[real] = said_features(compiler)
        with self._lock:
            self._entries, self._refused, self._users, self._was_read, self._features = entries, refused, users, True, features
        self._say()
        if self._list != before:  # last: a server that starts again is told all of them before it reads the project
            self._relisted()

    def _say(self) -> None:
        with self._lock:
            now = self._commands()
            news = {path: command for path, command in now.items() if self._told.get(path) != command}
            self._told |= news
            if news:
                self._tell(news)

    def _commands(self) -> dict[str, dict]:
        entries, users, root = self._entries, self._users, self._core.workspace.root
        if not entries:
            return self._guessed()
        found = {path: nearest_compiled(path, entries, users) for path in list(self._open)}
        told = {path: for_header(root, path, entries[source]) if path != source else as_told(entries[source]) for path, source in found.items() if source}
        told = {path: as_told(entry) for path, entry in self._refused.items()} | told
        needs = lambda path, command: path not in entries or str(root / path) in self._told or self._features_of(command) or path in self._refused  # noqa: E731
        return {str(root / path): self._with_features(command) for path, command in told.items() if needs(path, command)}

    def _guessed(self) -> dict[str, dict]:
        """Not when another list of commands is known, nor before the project's was looked for."""
        workspace = self._core.workspace
        if not self._was_read or self._core.compile_commands is not None:
            return {}
        made = {str(workspace.root / path): guessed(workspace.root, path, workspace.files()) for path in list(self._open)}
        return {path: command for path, command in made.items() if command is not None}

    def _features_of(self, command: dict) -> list[str]:
        compiler, _flags = split_command(command["compilationCommand"])
        return self._features.get(os.path.realpath(os.path.join(command["workingDirectory"], compiler)), [])

    def _with_features(self, command: dict) -> dict:
        compiler, flags = split_command(command["compilationCommand"])
        return {**command, "compilationCommand": [compiler, *self._features_of(command), *read_by_clang(flags)]}
