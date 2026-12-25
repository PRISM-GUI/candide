"""Which language server a language uses, the first one listed, and what formats it, the first one found, unless the
user's settings name another."""

from __future__ import annotations

import pathlib
import sys

from candide.core import programs, tools
from candide.core.languages import Formatter, Language, Server
from candide.core.settings import user_only

_BY_SERVER = Formatter("language server")
NO_FORMATTER = Formatter("nothing")


def chosen(language: Language) -> Server:
    saved = user_only().current.servers.get(language.name)
    return next((server for server in language.servers if server.name == saved), language.servers[0])


def formatters(language: Language) -> list[Formatter]:
    by_server = [_BY_SERVER] if all(each.command for each in language.formatters) else []
    return [*language.formatters, *by_server, NO_FORMATTER]


def formatter(language: Language) -> Formatter:
    """The one the user chose, there or not; else the first one found."""
    saved = user_only().current.formatters.get(language.name)
    known = formatters(language)
    return next((each for each in known if each.name == saved), None) or next(filter(installed, known))


def named(language: Language, name: str) -> Server:
    server = next((server for server in language.servers if server.name == name), None)
    if server is None:
        raise ValueError(f"{language.name} has no language server {name!r}")
    return server


def named_formatter(language: Language, name: str) -> Formatter:
    found = next((each for each in formatters(language) if each.name == name), None)
    if found is None:
        raise ValueError(f"{language.name} has no formatter {name!r}")
    return found


def command(server: Server | Formatter) -> list[str]:
    """Its command with the executable found: in the tools environment first, then on
    the PATH, then next to the interpreter."""
    return _found(server.command)


def lines_command(formatter: Formatter, first: int, last: int) -> list[str]:
    """What formats only the lines from `first` to `last`, counted from 1. ValueError when it cannot."""
    if not formatter.lines:
        raise ValueError(f"{formatter.name} formats whole files only")
    return [*command(formatter), *(_told(each, first, last) for each in formatter.lines)]


def _told(argument: str, first: int, last: int) -> str:
    return argument.replace("{first}", str(first)).replace("{last}", str(last)).replace("{after}", str(last + 1))


def imports_command(formatter: Formatter) -> list[str]:
    return _found(formatter.imports)


def _found(command: list[str]) -> list[str]:
    return [_executable(command[0]), *command[1:]]


def _executable(name: str) -> str:
    # the tools environment first: a server Candide installed wins over one of the same name
    installed_here = tools.executable(name)
    if installed_here.exists():
        return str(installed_here)
    return programs.find(name) or str(pathlib.Path(sys.executable).with_name(name))


def installed(server: Server | Formatter) -> bool:
    if not server.command:  # the language server formats, or nothing does
        return True
    return pathlib.Path(command(server)[0]).exists()


def _missing_note(server: Server | Formatter) -> list[str]:
    if installed(server):
        return []
    return ["not installed: install" if server.install else "not installed"]


def describe(server: Server | Formatter, current: bool) -> str:
    notes = (["current"] if current else []) + _missing_note(server)
    return f"{server.name} ({', '.join(notes)})" if notes else server.name


def choices(language: Language) -> list[tuple[str, str]]:
    """The pick list: (label, server name) for each server of the language."""
    current = chosen(language)
    return [
        (describe(server, server is current), server.name) for server in language.servers
    ]
