"""What Yosys and nextpnr say in the output of any build: a script, Meson or Make may run them, as LiteX does, without a word
to Candide's own build of a design. Pure, but for the lines of the files they name."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Sequence

from candide.core.facts import Fact
from candide.plugins.compiler_output import diagnostics
from candide.plugins.hdl_messages import read_messages

_RAN = re.compile(r"\byosys\b|\bnextpnr\b|^Info: (?:Device utilisation|Max frequency)", re.IGNORECASE)
_USE = re.compile(r"^Info: \s*(?P<kind>\w+):\s*(?P<used>\d+)/\s*(?P<there>\d+)\s+\d+%$")
_CLOCK = re.compile(r"^(?:Info|Warning|ERROR): Max frequency for clock\s+'(?P<clock>[^']+)':\s*(?P<can>[\d.]+) MHz \((?:PASS|FAIL) at (?P<needs>[\d.]+) MHz\)")
_LOGIC = ("LUT4", "TRELLIS_COMB", "ICESTORM_LC", "CPE_L2T4", "CPE_COMB")  # each family's word for it


def build_diagnostics(lines: Sequence[str], folder: pathlib.Path, root: pathlib.Path) -> list[Fact]:
    """What the compilers said, and the chip's tools."""
    found = diagnostics(lines, folder, root)
    if not any(map(_RAN.search, lines)):
        return found
    there = {(fact.location.path, fact.location.range.start.line, fact.message) for fact in found}
    of_chip = {(fact.location.path, fact.location.range.start.line, fact.message): fact for fact in read_messages(lines, root, folder=folder).facts}
    return [*found, *(fact for place, fact in of_chip.items() if place not in there)]


def chip_note(lines: Sequence[str]) -> str:
    """How full the chip is, and how fast each clock can go; "" when nothing was placed."""
    uses = {match["kind"]: match for line in lines if (match := _USE.match(line.rstrip()))}
    clocks = {match["clock"]: match for line in lines if (match := _CLOCK.match(line))}  # said before and after routing: the last counts
    logic = next((uses[kind] for kind in _LOGIC if kind in uses), None)
    full = f"{100 * int(logic['used']) / max(int(logic['there']), 1):.1f} % of the chip's logic used" if logic else ""
    return ", ".join(filter(None, [full, *map(_speed, clocks.values())]))


def _speed(clock: re.Match) -> str:
    can, needs = float(clock["can"]), float(clock["needs"])
    return f"clock {clock['clock']} up to {can:.0f} MHz ({needs:.0f} needed{', TOO SLOW' if can < needs else ''})"
