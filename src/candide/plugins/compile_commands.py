"""The command that compiles a file of the project; for a header, which nothing compiles, that of a file that includes it."""

from __future__ import annotations

import json
import os
import pathlib
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from candide.core.compile_flags import entry_words, is_msvc, split_command, without_outputs

if TYPE_CHECKING:
    from collections.abc import Callable

    from candide.core.core import Core

Users = Mapping[str, list[str]]  # file -> those that include it
_SOURCES = (".c", ".cc", ".cpp", ".cxx", ".c++")


def commands_file(core: Core) -> pathlib.Path:
    build = core.workspace.active_build
    return (build and build.compile_commands) or core.workspace.root / "compile_commands.json"


def read_entries(core: Core) -> dict[str, dict]:
    """Each compiled file of the project with its command; of a file that several targets compile, the first. ValueError
    when there is no such list."""
    root = core.workspace.root
    listed = json.loads(core.runner.read_text(commands_file(core)) or "")
    entries: dict[str, dict] = {}
    for entry in listed if isinstance(listed, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str) and isinstance(entry.get("directory"), str):
            whole = pathlib.Path(os.path.realpath(os.path.join(entry["directory"], entry["file"])))
            if whole.is_relative_to(root):
                entries.setdefault(whole.relative_to(root).as_posix(), entry)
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


def for_header(root: pathlib.Path, header: str, entry: dict) -> dict:
    """As clangd takes a command: `entry`, made to compile `header` instead of its own file."""
    folder, source = entry["directory"], os.path.realpath(os.path.join(entry["directory"], entry["file"]))
    compiler, flags = split_command(entry_words(entry))
    kept = [flag for flag in without_outputs(flags) if flag.startswith("-") or os.path.realpath(os.path.join(folder, flag)) != source]
    is_c = source.endswith(".c")
    if is_msvc(compiler):
        language = ["/TC" if is_c else "/TP"]
    else:
        language = ["-x", ("c" if is_c else "c++") + ("" if header.endswith(_SOURCES) else "-header")]
    return {"workingDirectory": folder, "compilationCommand": [compiler, *kept, *language, str(root / header)]}


class HeaderCommands:
    """Tells clangd how to compile the open headers. By itself it borrows the command of a file with a similar name, which
    may be another target's: the header then shows errors that no build has. `tell`, called from any thread, is given
    commands by the whole path of their file."""

    def __init__(self, core: Core, tell: Callable[[dict[str, dict]], None]):
        self._core, self._tell = core, tell
        self._open: set[str] = set()
        self._told: dict[str, dict] = {}
        self._entries: dict[str, dict] = {}
        self._users: Users = {}
        self._worker: ThreadPoolExecutor | None = None  # once there is a header
        self._unsubscribe: list[Callable[[], None]] = []

    def opened(self, path: str) -> None:
        self._open.add(path)
        self._start()
        self._say()

    def closed(self, path: str) -> None:
        self._open.discard(path)

    def of_open(self) -> dict[str, dict]:
        """For a server that starts: it was told nothing."""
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

    def _read_soon(self) -> None:
        try:
            self._worker.submit(self._read)
        except RuntimeError:
            return  # stopped

    def _read(self) -> None:
        try:
            self._entries = read_entries(self._core)
        except ValueError:
            self._entries = {}
        self._users = users_of(self._core.module_map.uses())
        self._say()

    def _say(self) -> None:
        now = self._commands()
        news = {path: command for path, command in now.items() if self._told.get(path) != command}
        self._told |= news
        if news:
            self._tell(news)

    def _commands(self) -> dict[str, dict]:
        entries, users, root = self._entries, self._users, self._core.workspace.root
        found = {path: nearest_compiled(path, entries, users) for path in list(self._open) if path not in entries}
        return {str(root / path): for_header(root, path, entries[source]) for path, source in found.items() if source is not None}
