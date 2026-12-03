"""Which language server a language uses: the first one listed, unless the user chose another.
The choice lives in the user's settings, one `language = "server"` line per language."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import tomllib

from candide.core import tools
from candide.core.languages import Language, Server
from candide.core.trust import user_settings


def _file() -> pathlib.Path:
    return user_settings() / "languages.toml"


def _saved() -> dict:
    try:
        return tomllib.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def chosen(language: Language) -> Server:
    saved = _saved().get(language.name)
    return next(
        (server for server in language.servers if server.name == saved),
        language.servers[0],
    )


def named(language: Language, name: str) -> Server:
    server = next((server for server in language.servers if server.name == name), None)
    if server is None:
        raise ValueError(f"{language.name} has no language server {name!r}")
    return server


def choose(language: Language, name: str) -> None:
    named(language, name)
    _write({**_saved(), language.name: name})


def _write(values: dict) -> None:
    file = _file()
    file.parent.mkdir(parents=True, exist_ok=True)
    temporary = file.with_name(file.name + ".tmp")
    temporary.write_text(
        "".join(
            f"{json.dumps(key)} = {json.dumps(value)}\n" for key, value in values.items()
        ),
        encoding="utf-8",
    )
    try:
        os.replace(temporary, file)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def command(server: Server) -> list[str]:
    """The server's command with its executable found: in the tools environment first, then on
    the PATH, then next to the interpreter."""
    return [_executable(server.command[0]), *server.command[1:]]


def _executable(name: str) -> str:
    # the tools environment first: a server Candide installed wins over one of the same name
    installed_here = tools.executable(name)
    if installed_here.exists():
        return str(installed_here)
    return shutil.which(name) or str(pathlib.Path(sys.executable).with_name(name))


def installed(server: Server) -> bool:
    return pathlib.Path(command(server)[0]).exists()


def _missing_note(server: Server) -> list[str]:
    if installed(server):
        return []
    return ["not installed: install" if server.install else "not installed"]


def describe(server: Server, current: bool) -> str:
    notes = (["current"] if current else []) + _missing_note(server)
    return f"{server.name} ({', '.join(notes)})" if notes else server.name


def choices(language: Language) -> list[tuple[str, str]]:
    """The pick list: (label, server name) for each server of the language."""
    current = chosen(language)
    return [
        (describe(server, server is current), server.name) for server in language.servers
    ]
