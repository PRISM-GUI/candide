"""The text of a first test bench for a module: a clock, a reset, every port wired, and where to write what is expected. Pure."""

from __future__ import annotations

import re
from dataclasses import dataclass

from candide.plugins.hdl_mixed import closing
from candide.plugins.hdl_project import VHDL, ProjectError, language_of, without_comments

_DIRECTION = re.compile(r"\s*(input|output|inout)\b")
_NET = re.compile(r"\s*(?:wire|reg|logic|tri|var)\b")
_SIGNED = re.compile(r"\s*signed\b")
_RANGES = re.compile(r"\s*((?:\[[^\]]*\]\s*)*)")
_OWN_TYPE = re.compile(r"\s*(\w+(?:::\w+)?)\s+(?=[\w\[])")  # "state_t s", "int count"
_NAME = re.compile(r"\s*(\w+)\s*(?:=.*)?$", re.DOTALL)
_PARAMETER = re.compile(r"(?:^|,)\s*(?:parameter\b)?[^,=]*?\b(\w+)\s*=\s*((?:[^,()]|\([^()]*\))+)")
_CLOCK = re.compile(r"(?:^|_)(?:i_)?(?:clk|clock)|(?:clk|clock)(?:_?i)?$", re.IGNORECASE)
_RESET = re.compile(r"(?:^|_)a?(?:n?rst|n?reset)", re.IGNORECASE)
_LOW = re.compile(r"(?:^|_)a?n_?(?:rst|reset)|(?:rst|reset)_?n(?:_?i)?$", re.IGNORECASE)
_CONTEXT = re.compile(r"^[ \t]*(?:library|use)\b[^;]*;", re.IGNORECASE | re.MULTILINE)
_BITS = re.compile(r"(?:std_u?logic_vector|unsigned|signed|u_(?:un)?signed|bit_vector)\b", re.IGNORECASE)
_BIT = re.compile(r"(?:std_u?logic|bit)$", re.IGNORECASE)
_ONE_BIT = ("", "std_logic", "std_ulogic", "bit")


@dataclass(frozen=True)
class Port:
    name: str
    kind: str  # "in", "out" or "inout"
    type: str  # as the module writes it: "[7:0]", "unsigned(7 downto 0)", or nothing for one bit of Verilog


@dataclass(frozen=True)
class Header:
    """What a module shows of itself."""

    name: str
    ports: tuple[Port, ...]
    values: tuple[tuple[str, str, str], ...] = ()  # its parameters or generics: name, type, value ("" for none given)
    context: tuple[str, ...] = ()  # the libraries of VHDL it names

    def inputs(self) -> list[Port]:
        return [port for port in self.ports if port.kind == "in"]

    def clocks(self) -> list[Port]:
        return [port for port in self.inputs() if port.type.lower() in _ONE_BIT and _CLOCK.search(port.name)]

    def resets(self) -> list[Port]:
        return [port for port in self.inputs() if port.type.lower() in _ONE_BIT and _RESET.search(port.name)]


def header_of(path: str, text: str, name: str) -> Header:
    code = without_comments(path, text)
    return _entity(code, name) if language_of(path) == VHDL else _module(code, name)


def new_bench(path: str, text: str, name: str) -> str:
    """A test bench named after the module, in its language."""
    header = header_of(path, text, name)
    if not header.ports:
        raise ProjectError(f"{name} has no port: it is a test bench already")
    return _vhdl(header) if language_of(path) == VHDL else _verilog(header)


# Verilog


def _module(code: str, name: str) -> Header:
    start = re.search(rf"^[ \t]*module\s+(?:automatic\s+)?{re.escape(name)}\b", code, re.MULTILINE)
    if start is None:
        raise ProjectError(f"no module {name} in this file")
    at, end = start.end(), code.find("endmodule", start.end())
    values: tuple = ()
    if parameters := re.compile(r"\s*#\s*\(").match(code, at):
        at = closing(code, parameters.end())
        values = tuple((each[1], "", each[2].strip()) for each in _PARAMETER.finditer(code[parameters.end() : at]))
        at += 1
    if (opening := re.compile(r"\s*\(").match(code, at)) is None:
        return Header(name, (), values)
    close = closing(code, opening.end())
    said = _split(code[opening.end() : close], ",")
    body = code[close : end if end >= 0 else len(code)]
    values = values or tuple((each[1], "", each[2].strip()) for line in re.findall(r"^\s*parameter\b([^;]*);", body, re.MULTILINE) for each in _PARAMETER.finditer(line))
    if not any(_DIRECTION.match(each) for each in said):  # the ports are declared below, as Verilog did before 2001
        said = [each for line in re.findall(r"^\s*((?:input|output|inout)\b[^;]*);", body, re.MULTILINE) for each in _split(line, ",")] or said
    return Header(name, _verilog_ports(said), values)


def _verilog_ports(said: list[str]) -> tuple[Port, ...]:
    """One that says no direction is as the one before it."""
    ports, kind, type = [], "", ""
    for whole in said:
        each = whole
        if match := _DIRECTION.match(each):
            kind, each = {"input": "in", "output": "out", "inout": "inout"}[match[1]], each[match.end() :]
            if net := _NET.match(each):
                each = each[net.end() :]
            own = _SIGNED.match(each) or _OWN_TYPE.match(each)
            ranges = _RANGES.match(each, own.end() if own else 0)
            type = " ".join(filter(None, [own[0].strip() if own else "", ranges[1].strip()]))
            each = each[ranges.end() :]
        if kind and (name := _NAME.fullmatch(each)):
            ports.append(Port(name[1], kind, type))
        elif whole.strip():
            raise ProjectError(f"a port that Candide cannot read: {' '.join(whole.split())[:80]}")
    return tuple(ports)


def _verilog(module: Header) -> str:
    clock, resets = next(iter(module.clocks()), None), module.resets()
    given = "".join(f"  localparam {name} = {value};\n" for name, _type, value in module.values)
    declared = "".join(f"  {_declared(port)};\n" for port in module.ports)
    values = f" #({', '.join(f'.{name}({name})' for name, *_ in module.values)})" if module.values else ""
    wired = _wrapped([f".{port.name}({port.name})" for port in module.ports], "    ")
    ticks = f"  always #5 {clock.name} = ~{clock.name};  // a period of 10 ns\n\n" if clock else ""
    wait = (lambda count: f"repeat ({count}) @(negedge {clock.name});") if clock else (lambda count: f"#{count * 10};")
    steps = [f"{port.name} = {int(not _LOW.search(port.name))};" for port in resets]
    steps += [wait(2), *(f"{port.name} = {int(bool(_LOW.search(port.name)))};" for port in resets), ""] if resets else []
    why = "// Inputs change at the falling edge: the design reads them at the rising one." if clock else "// Give the inputs their values here."
    out = next((port for port in module.ports if port.kind == "out"), None)
    check = [f'// if ({out.name} !== 1) $error("{out.name}: expected 1, got %0d", {out.name});'] if out else []
    body = "\n".join(f"    {line}".rstrip() for line in [*steps, why, wait(100), *check, "$finish;"])
    return (
        f"`timescale 1ns / 1ps\n\nmodule {module.name}_tb;\n{given}{declared}\n{ticks}"
        f"  {module.name}{values} dut (\n{wired}\n  );\n\n  initial begin\n{body}\n  end\nendmodule\n"
    )


def _declared(port: Port) -> str:
    if port.type and not port.type.startswith(("[", "signed")):  # a type of its own, which 0 may be no value of
        return f"{port.type} {port.name}"
    words = " ".join(filter(None, ["reg" if port.kind == "in" else "wire", port.type, port.name]))
    return f"{words} = 0" if port.kind == "in" else words


# VHDL


def _entity(code: str, name: str) -> Header:
    start = re.search(rf"^[ \t]*entity\s+{re.escape(name)}\s+is\b", code, re.IGNORECASE | re.MULTILINE)
    if start is None:
        raise ProjectError(f"no entity {name} in this file")
    end = re.compile(r"^[ \t]*end\b", re.IGNORECASE | re.MULTILINE).search(code, start.end())
    body = code[start.end() : end.start() if end else len(code)]
    values = tuple((name, kind, value) for name, _way, kind, value in _clause(body, "generic"))
    ports = tuple(Port(name, {"in": "in", "out": "out", "buffer": "out"}.get(way, "inout"), kind) for name, way, kind, _value in _clause(body, "port"))
    return Header(name, ports, values, tuple(dict.fromkeys(" ".join(line.split()) for line in _CONTEXT.findall(code[: start.start()]))))


def _clause(body: str, word: str) -> list[tuple[str, str, str, str]]:
    """Of "port (a, b : in bit := '0'; ...)": name, direction, type and value of each."""
    if (start := re.search(rf"\b{word}\s*\(", body, re.IGNORECASE)) is None:
        return []
    found = []
    for said in _split(body[start.end() : closing(body, start.end())], ";"):
        names, _, rest = said.partition(":")
        kind, _, value = rest.partition(":=")
        way = re.match(r"\s*(in|out|inout|buffer)\b", kind, re.IGNORECASE)
        kind = " ".join(kind[way.end() if way else 0 :].split())
        found += [(name.split()[-1], way[1].lower() if way else "in", kind, " ".join(value.split())) for name in names.split(",") if name.strip()]
    return found


def _vhdl(entity: Header) -> str:
    clock, resets = next(iter(entity.clocks()), None), entity.resets()
    missing = [name for name, _type, value in entity.values if not value]
    if missing:
        raise ProjectError(f"{entity.name} gives no value to {', '.join(missing)}: write one in its generics first")
    context = "\n".join(entity.context)
    given = "".join(f"  constant {name} : {kind} := {value};\n" for name, kind, value in entity.values)
    given += "  constant PERIOD : time := 10 ns;\n"
    declared = "".join(f"  signal {port.name} : {port.type}{_first_value(port)};\n" for port in entity.ports)
    ticks = f"  {clock.name} <= not {clock.name} after PERIOD / 2;\n\n" if clock else ""
    generics = f"    generic map (\n{_wrapped([f'{name} => {name}' for name, *_ in entity.values], '      ')}\n    )\n" if entity.values else ""
    wired = _wrapped([f"{port.name} => {port.name}" for port in entity.ports], "      ")
    steps = [f"{port.name} <= '{int(not _LOW.search(port.name))}';" for port in resets]
    steps += ["wait for 2 * PERIOD;", *(f"{port.name} <= '{int(bool(_LOW.search(port.name)))}';" for port in resets), ""] if resets else []
    out = next((port for port in entity.ports if port.kind == "out" and _BIT.match(port.type)), None)
    check = [f"-- assert {out.name} = '1' report \"{out.name}: expected 1\" severity error;"] if out else []
    body = "\n".join(f"    {line}".rstrip() for line in [*steps, "-- Give the inputs their values here.", "wait for 100 * PERIOD;", *check, "std.env.finish;"])
    return (
        f"{context}{chr(10) * 2 if context else ''}entity {entity.name}_tb is\nend entity;\n\n"
        f"architecture sim of {entity.name}_tb is\n{given}{declared}begin\n{ticks}"
        f"  dut : entity work.{entity.name}\n{generics}    port map (\n{wired}\n    );\n\n  process\n  begin\n{body}\n  end process;\nend architecture;\n"
    )


def _first_value(port: Port) -> str:
    if port.kind != "in":
        return ""
    return " := '0'" if _BIT.match(port.type) else " := (others => '0')" if _BITS.match(port.type) else ""


# Both


def _wrapped(words: list[str], indent: str) -> str:
    """As many in a line as fit."""
    lines = [""]
    for word in words:
        if lines[-1] and len(lines[-1]) + len(word) > 90:
            lines.append("")
        lines[-1] += f"{' ' if lines[-1] else ''}{word},"
    return "\n".join(indent + line for line in lines).rstrip(",")


def _split(text: str, at: str) -> list[str]:
    """At the separators that are in no parenthesis or bracket."""
    parts, depth, start = [], 0, 0
    for index, letter in enumerate(text):
        depth += (letter in "([{") - (letter in ")]}")
        if letter == at and depth == 0:
            parts.append(text[start:index])
            start = index + 1
    return [*parts, text[start:]]
