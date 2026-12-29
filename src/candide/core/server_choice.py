"""Which language server a language uses, the first one listed, and what formats it, the first one found, unless the
user's settings name another."""

from __future__ import annotations

import pathlib
import sys

from candide.core import fpga_tools, npm, programs, released, rustup, tools
from candide.core.languages import Formatter, Language, Server
from candide.core.settings import user_only

_BY_SERVER = Formatter("language server")
NO_FORMATTER = Formatter("nothing")


def chosen(language: Language) -> Server:
    saved = user_only().current.servers.get(language.name)
    return next((server for server in language.servers if server.name == saved), language.servers[0])


def formatters(language: Language) -> list[Formatter]:
    by_server = [_BY_SERVER] if language.servers and all(each.command for each in language.formatters) else []
    return [*language.formatters, *by_server, NO_FORMATTER]


def formatter(language: Language) -> Formatter:
    """The one the user chose, there or not; else the first one found."""
    saved = user_only().current.formatters.get(language.name)
    known = formatters(language)
    return next((each for each in known if each.name == saved), None) or next(filter(installed, known))


def formats_on_save(language: Language) -> bool:
    """A project's settings and build files keep their own layout until the user says what formats them."""
    return not language.aside or language.name in user_only().current.formatters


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


def command(program: Server | Formatter) -> list[str]:
    """Its command with the executable found: in the tools environment first, then among what npm installed there, then
    among the programs Candide downloaded, then on the PATH, then next to the interpreter, then among the FPGA tools."""
    return _found(program, program.command)


def lines_command(formatter: Formatter, first: int, last: int) -> list[str]:
    """What formats only the lines from `first` to `last`, counted from 1. ValueError when it cannot."""
    if not formatter.lines:
        raise ValueError(f"{formatter.name} formats whole files only")
    return [*command(formatter), *(_told(each, first, last) for each in formatter.lines)]


def _told(argument: str, first: int, last: int) -> str:
    return argument.replace("{first}", str(first)).replace("{last}", str(last)).replace("{after}", str(last + 1))


def imports_command(formatter: Formatter) -> list[str]:
    return _found(formatter, formatter.imports)


def _found(program: Server | Formatter, command: list[str]) -> list[str]:
    name, *arguments = command
    if program.npm and not tools.has(name) and (by_node := npm.program(name, program.npm)):
        return [*by_node, *arguments]
    if not tools.has(name) and (ours := released.program(name, program.release)):
        return [str(ours), *arguments]
    return [_executable(name), *arguments]


def _executable(name: str) -> str:
    # the tools environment first: a server Candide installed wins over one of the same name
    if tools.has(name):
        return str(tools.executable(name))
    if name != pathlib.PurePath(name).name:  # a path is one program, not a name to look for
        whole = programs.find(name) or name
        return rustup.real(whole) if rustup.is_proxy(whole) else whole
    beside_python = pathlib.Path(sys.executable).with_name(name)
    found = programs.find(name) or (None if beside_python.exists() else programs.find(name, [str(fpga_tools.suite_dir() / "bin")])) or str(beside_python)
    return rustup.real(found) if rustup.is_proxy(found) else found


def installed(server: Server | Formatter) -> bool:
    if not server.command:  # the language server formats, or nothing does
        return True
    return pathlib.Path(command(server)[0]).exists()


def _missing_note(server: Server | Formatter) -> list[str]:
    if installed(server):
        return []
    return ["not installed: install" if server.installable or server.get else "not installed"]


def describe(server: Server | Formatter, current: bool) -> str:
    notes = (["current"] if current else []) + _missing_note(server)
    return f"{server.name} ({', '.join(notes)})" if notes else server.name


def choices(language: Language) -> list[tuple[str, str]]:
    """The pick list: (label, server name) for each server of the language."""
    current = chosen(language)
    return [
        (describe(server, server is current), server.name) for server in language.servers
    ]
