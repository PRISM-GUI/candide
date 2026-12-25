"""architecture: services in groups, and wires from a side of one to a side of another."""

import re
from dataclasses import dataclass, field

from candide.core.mermaid.builder import Builder
from candide.core.mermaid.model import Architecture, Group, Service, Wire
from candide.core.mermaid.settings import title_above
from candide.core.mermaid.text import bare_lines, is_aside, short_label

HEADER = re.compile(r"^architecture(?:-beta)?$")
MOST_SERVICES, MOST_GROUPS, MOST_WIRES, MOST_DEPTH = 100, 40, 200, 6
_ID = r"\w[\w-]*+"
_TITLE = r"""\[\s*+(?P<title>"[^"]*+"|'[^']*+'|[^\]]*+)\s*+\]"""
_THING = re.compile(rf"""^(?P<kind>group|service|junction)\s++(?P<id>{_ID})\s*+(?:\((?P<icon>[^()]*+)\))?+\s*+(?:{_TITLE})?+(?:\s*+\bin\s++(?P<group>{_ID}))?+$""")
_WIRE = re.compile(
    rf"^(?P<source>{_ID})(?P<from_group>\{{group\}})?+\s*+:\s*+(?P<source_side>[LRTB])\s*+(?P<tail><)?+\s*+"
    rf"-(?:\[(?P<label>[^\]]*+)\])?+-\s*+(?P<head>>)?+\s*+(?P<target_side>[LRTB])\s*+:\s*+(?P<target>{_ID})(?P<to_group>\{{group\}})?+$"
)
_ALIGN = re.compile(rf"^align\s++(?P<way>row|column)(?P<ids>(?:\s++{_ID}){{2,}})$")
_SIDES = {"L": "left", "R": "right", "T": "up", "B": "down"}


@dataclass
class _Reading:
    services: dict[str, Service] = field(default_factory=dict)
    groups: dict[str, Group] = field(default_factory=dict)
    wires: list[tuple[int, Wire]] = field(default_factory=list)  # each with its line
    aligned: list[tuple[int, str, tuple[str, ...]]] = field(default_factory=list)


def read(b: Builder, lines: list[tuple[int, str]]) -> None:
    """`lines`: numbered; the first is the header."""
    title, reading = title_above(b.settings), _Reading()
    for line, stmt in bare_lines(lines[1:]):
        if is_aside(stmt):
            continue
        if stmt.startswith("title "):
            title = stmt.removeprefix("title")
            continue
        try:
            _read_line(reading, stmt, line)
        except ValueError as error:
            b.error(line, str(error))
        if len(reading.services) > MOST_SERVICES or len(reading.groups) > MOST_GROUPS or len(reading.wires) > MOST_WIRES:
            b.error(line, f"an architecture has at most {MOST_SERVICES} services, {MOST_GROUPS} groups and {MOST_WIRES} wires")
            break
    _check_names(b, reading)
    if not reading.services and not b.errors:
        b.error(lines[0][0], "nothing to draw: an architecture needs services such as service db(database)[Orders]")
    b.chart = Architecture(
        short_label(title), tuple(reading.services.values()), tuple(reading.groups.values()),
        tuple(wire for _line, wire in reading.wires), tuple((way, ids) for _line, way, ids in reading.aligned),
    )  # fmt: skip


def _read_line(reading: _Reading, stmt: str, line: int) -> None:
    if m := _THING.match(stmt):
        _add(reading, m.groupdict(), line)
    elif m := _WIRE.match(stmt):
        reading.wires.append((line, _wire(m)))
    elif m := _ALIGN.match(stmt):
        reading.aligned.append((line, "right" if m["way"] == "row" else "down", tuple(m["ids"].split())))
    else:
        raise ValueError(f"cannot read this line: {short_label(stmt)!r}; a wire goes as in web:R --> L:db")


def _add(reading: _Reading, told: dict, line: int) -> None:
    id, group = told["id"], told["group"]
    if id in reading.services or id in reading.groups:
        raise ValueError(f"there is a {id[:200]!r} already")
    if group is not None and group not in reading.groups:
        raise ValueError(f"no group is called {group[:200]!r} yet")
    label = short_label((told.get("title") or "").strip("'")) or ("" if told["kind"] == "junction" else id[:200])
    if told["kind"] == "group":
        if _depth(reading, group) == MOST_DEPTH:
            raise ValueError(f"a group is at most {MOST_DEPTH} deep in others")
        reading.groups[id] = Group(id, label, group, line)
    else:
        icon = short_label((told.get("icon") or "").strip())
        reading.services[id] = Service(id, label, icon, group, told["kind"] == "junction")


def _depth(reading: _Reading, group: str | None) -> int:
    depth = 0
    while group is not None:
        group, depth = reading.groups[group].parent, depth + 1
    return depth


def _wire(m: re.Match) -> Wire:
    return Wire(
        m["source"], m["target"], _SIDES[m["source_side"]], _SIDES[m["target_side"]], short_label(m["label"] or ""),
        bool(m["tail"]), bool(m["head"]), m["from_group"], m["to_group"],
    )  # fmt: skip


def _check_names(b: Builder, reading: _Reading) -> None:
    """Services may be named before their own line; then a wire's `{group}` is the one around its service."""
    wires = []
    for line, wire in reading.wires:
        unknown = _unknown(reading, (wire.source, wire.target))
        if unknown:
            b.error(line, unknown)
            continue
        held = {end: reading.services[id].group for end, id in (("from_group", wire.source), ("to_group", wire.target)) if getattr(wire, end)}
        if None in held.values():
            b.error(line, "{group} is for a service in a group")
        elif wire.source == wire.target:
            b.error(line, "a wire goes from a service to another one")
        else:
            wires.append((line, Wire(**{**wire.__dict__, **held})))
    reading.wires = wires
    for line, _way, ids in reading.aligned:
        if unknown := _unknown(reading, ids):
            b.error(line, unknown)


def _unknown(reading: _Reading, ids: tuple[str, ...]) -> str:
    if id := next((id for id in ids if id not in reading.services), None):
        named = "a group; name one of its services, as in web{group}:R" if id in reading.groups else "not a service"
        return f"{id[:200]!r} is {named}"
    return ""
