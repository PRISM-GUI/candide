"""What fills a program that was built: read with `nm`, and with `addr2line` for the lines."""

from __future__ import annotations

import pathlib

from candide.core import program_map
from candide.core.board_addresses import addr2line
from candide.core.compile_flags import entry_words, split_command
from candide.core.profiles import Profile
from candide.plugins.binary_sizes import nm_lines
from candide.plugins.compile_commands import read_entries

_MOST_PLACED = 1_500  # the largest: of hundreds of megabytes, each takes a while


def read_sizes(core, title: str, program: pathlib.Path) -> Profile:
    root = core.workspace.root
    parts = program_map.sections(program)
    named = program_map.symbols(nm_lines(core.runner, root, program))
    code = [symbol.address for symbol in named if any(part.kind == "Code" and part.holds(symbol.address) for part in parts)][:_MOST_PLACED]
    places = _places(core, program, code)
    note = "" if named else "it has no names: it was stripped"
    return program_map.program_map(title, parts, named, places, root, note)


def _places(core, program: pathlib.Path, addresses: list[int]) -> dict[int, str]:
    root = core.workspace.root
    if not addresses or (tool := addr2line(_compilers(core), root)) is None:
        return {}
    said: list[str] = []
    ended = core.programs.aside([tool, "-e", str(program), *map(hex, addresses)], root, said.append)
    return {address: place for address, place in zip(addresses, program_map.said_places(said)) if place} if ended and len(said) == len(addresses) else {}


def _compilers(core) -> list[str]:
    try:
        return sorted({split_command(entry_words(entry))[0] for entry in read_entries(core).values()})
    except ValueError:
        return []
