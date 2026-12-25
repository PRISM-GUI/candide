"""A design as boxes and wires: each module with the modules inside it, what is written between them, and what leads from
one to the other. Read from the netlist Yosys writes (write_json), which is the same for every language. Pure."""

from __future__ import annotations

import json
import re
from collections import defaultdict, deque
from collections.abc import Callable, Collection, Container, Iterable
from dataclasses import dataclass, field

from candide.core.soc import Soc
from candide.plugins.hdl_netlist import CLOCK_PINS, FOLDER, BlocksError, Box, Module, Port, Wire, bits_of, is_register, place_of, signal_name
from candide.plugins.hdl_project import MIXED, PYTHON, VERILOG, VHDL
from candide.plugins.hdl_schematic import MOST_PARTS, schematic, states_module
from candide.plugins.hdl_signals import shared_code
from candide.plugins.hdl_states import Machine, amaranth_state_names, drivers_of, machine_of, state_names

MOST_LOGIC = 12  # boxes of logic in a module; more are shown as one
_CLOCK_WORD = re.compile(r"(?:sys|a|s)?(?:clk|clock|rst|reset)n?\d*", re.IGNORECASE)
_RESET_WORD = re.compile(r"(?:sys|a|s)?(?:rst|reset)n?\d*", re.IGNORECASE)
_GHDL_WIRE = re.compile(r"n\d+")  # one GHDL named itself
_GHDL_MODULE = re.compile(r"_B\w+$")  # it adds the architecture and the generics to an entity's name
_DIRECTIONS = {"input": "in", "output": "out", "inout": "inout"}


@dataclass(frozen=True)
class Design:
    top: str
    modules: dict[str, Module]
    soc: Soc | None = None  # what LiteX says of the system it made
    schematics: dict[str, Module] = field(default_factory=dict)  # of the boxes of logic, by their `module`
    machines: dict[str, Module] = field(default_factory=dict)  # the states of the registers that keep one, by their `module`

    def of(self, box: Box) -> Module | None:
        """What is in it, when that can be shown."""
        return self.modules.get(box.module) or self.schematics.get(box.module) or self.machines.get(box.module)

    def named(self, name: str) -> str:
        """The module of that name, or the one of the box of that name; "" is the top one."""
        found = [key for key, module in self.modules.items() if name in (key, module.title)]
        found += [box.module for module in self.modules.values() for box in module.boxes if box.module in self.modules and box.name == name]
        if not name or not found:
            if name:
                raise BlocksError(f"no module nor box named {name}")
            return self.top
        return found[0]

    def way_to(self, path: str, line: int) -> tuple[tuple[str, ...], str] | None:
        """The box of the code at that line, or of the nearest line above it: the boxes to go into from the top module, and its name."""
        best, waiting, met = None, deque([((), self.top)]), {self.top}
        while waiting:
            way, key = waiting.popleft()
            for box in self.modules[key].boxes:
                if box.path == path and box.line <= line and (best is None or box.line > best[0]):
                    best = box.line, way, box.name
                if box.module in self.modules and box.module not in met:
                    met.add(box.module)
                    waiting.append(((*way, box.name), box.module))
        return None if best is None else best[1:]

    def way_to_part(self, part: str) -> tuple[tuple[str, ...], str] | None:
        """The box of a module by the names to it, as "u1.fifo"; "" for the logic of the top one. A name may have dots of its own."""
        way, key, left = [], self.top, part
        while key in self.modules:
            boxes = self.modules[key].boxes
            if not left:
                logic = next((box.name for box in boxes if box.kind == "logic"), None)
                return (tuple(way), logic) if logic else None
            box = max((box for box in boxes if f"{left}.".startswith(f"{box.name}.") and box.kind not in ("input", "output", "logic")), key=lambda box: len(box.name), default=None)
            if box is None:
                return None
            left = left[len(box.name) + 1 :]
            if not left:
                return tuple(way), box.name
            way, key = [*way, box.name], box.module
        return None


def read_design(
    netlist: bytes, language: str = VERILOG, read_text: Callable[[str], str | None] = lambda _path: None, files: Collection[str] = ()
) -> Design:
    """`read_text`: a file of the project, where the names of states are looked for; `files`: the design's, that may have them in a package."""
    try:
        modules = json.loads(netlist)["modules"]
        clocks = _Clocks(modules)
        readers = {key: _Reader(key, module, modules, clocks, language) for key, module in modules.items()}
        read = {key: reader.module() for key, reader in readers.items()}
        machines = {key: made for reader in readers.values() for key, made in reader.machines(read_text, files).items()}
        schematics = {key: made for reader in readers.values() for key, made in reader.schematics(machines).items()}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise BlocksError("Yosys wrote no netlist that can be read") from error
    if not read:
        raise BlocksError("the design has no module")
    top = next((key for key, module in modules.items() if "top" in module["attributes"]), next(iter(read)))
    return Design(top, read, schematics=schematics, machines=machines)


class _Clocks:
    """What drives the clocks and resets of each module, there or further down: its bits, and its input ports; and what is read as
    data, which a clock may be too."""

    def __init__(self, modules: dict):
        self._modules = modules
        self._found: dict[str, set[str]] = {}
        self._as_data: dict[str, set[str]] = {}

    def ports(self, key: str) -> set[str]:
        if key not in self._found:
            self._found[key] = set()  # for a module that would hold itself
            driven = self.bits(key)
            ports = self._modules.get(key, {"ports": {}})["ports"]
            self._found[key] = {
                name for name, port in ports.items() if port["direction"] == "input" and driven & set(port["bits"])
            }
        return self._found[key]

    def read_as_data(self, key: str) -> set[str]:
        """The input ports that a gate, a register's data or an output has. A reset without a pin of its own is read by gates too: it is left out."""
        if key not in self._as_data:
            self._as_data[key] = set()  # for a module that would hold itself
            read = self.data_bits(key)
            ports = self._modules.get(key, {"ports": {}})["ports"]
            self._as_data[key] = {
                name for name, port in ports.items() if port["direction"] == "input" and read & set(port["bits"]) and not _names_a_reset(name)
            }
        return self._as_data[key]

    def data_bits(self, key: str) -> set[int]:
        module = self._modules.get(key, {"ports": {}, "cells": {}})
        read = [port["bits"] for port in module["ports"].values() if port["direction"] != "input"]
        read += [cell["connections"][pin] for cell in module["cells"].values() for pin in self.data_pins(cell)]
        return {bit for bits in read for bit in bits if isinstance(bit, int)}

    def data_pins(self, cell: dict) -> set[str]:
        """Those that read data; of a block of the chip, whose pins say nothing of it, none."""
        if _is_logic(cell):
            return {pin for pin in cell["connections"] if cell["port_directions"][pin] == "input" and pin not in CLOCK_PINS}
        return self.read_as_data(cell["type"]) & set(cell["connections"])

    def bits(self, key: str) -> set[int]:
        found = set()
        for cell in self._modules.get(key, {"cells": {}})["cells"].values():
            pins = CLOCK_PINS if _is_logic(cell) else self.ports(cell["type"])
            for pin in pins & set(cell["connections"]):
                found.update(bit for bit in cell["connections"][pin] if isinstance(bit, int))
        return found


class _Reader:
    """One module of the netlist. A bit is a number there; the wires are found bit by bit."""

    def __init__(self, key: str, module: dict, modules: dict, clocks: _Clocks, language: str):
        self._key, self._raw, self._modules, self._language = key, module, modules, language
        self._vhdl = self._is_vhdl(key)
        self._names = self._names_of_bits()
        self._clocks = clocks
        self._everywhere = clocks.bits(key) | self._bits_named(_names_a_clock)
        self._drawn_too = (self._everywhere & clocks.data_bits(key)) - self._bits_named(_names_a_reset)
        self._from_outside = {bit for port in module["ports"].values() if port["direction"] == "input" for bit in port["bits"]}
        self._boxes: list[Box] = []
        self._names_of_states: dict[str, dict[int, str]] = {}  # by the signal that keeps them
        self._logic: dict[int, list[dict]] = {}  # the cells of each box of logic
        self._drivers: dict[int, list[int]] = defaultdict(list)
        self._readers: dict[int, list[int]] = defaultdict(list)

    def module(self) -> Module:
        self._add_edges()
        blocks = {name: cell for name, cell in self._raw["cells"].items() if not _is_logic(cell)}
        for name, cell in sorted(blocks.items(), key=lambda block: "port_directions" not in block[1]):
            self._add_block(name, cell)
        self._add_logic([cell for cell in self._raw["cells"].values() if _is_logic(cell)])
        return Module(
            self._title(self._key), tuple(_ports_of(self._raw)), tuple(self._boxes), tuple(self._wires()), self._names_everywhere()
        )

    def schematics(self, machines: Container[str]) -> dict[str, Module]:
        """Once `machines` were. `machines`: the keys of those found."""
        states_of = lambda name: key if (key := self._machine_key(name)) in machines else ""
        made = {
            self._boxes[box].module: schematic(self._boxes[box].name, cells, self._spelled, self._everywhere, self._read_outside(box), states_of, self._called)
            for box, cells in self._logic.items() if self._boxes[box].module
        }
        return {key: module for key, module in made.items() if module.boxes}  # none is left of a test that nothing reads

    def _called(self, signal: str, value: int) -> str:
        return self._names_of_states.get(signal, {}).get(value, str(value))

    def _machine_key(self, register: str) -> str:
        return f"{self._key}/states of {register}"

    def machines(self, read_text: Callable[[str], str | None], files: Collection[str]) -> dict[str, Module]:
        found = {}
        for cells in self._logic.values():
            drivers = drivers_of(cells)
            for register in filter(is_register, cells):
                value = [bit for bit in register["connections"].get("Q", ()) if isinstance(bit, int)]
                machine = machine_of(register, drivers, self._named, self._first_value(value))
                names = self._spelled(value)
                if machine is not None and len(names) == 1:
                    signal = signal_name(names[0])
                    self._names_of_states[signal] = self._state_names(signal, machine, read_text, files)
                    found[self._machine_key(names[0])] = states_module(signal, machine, self._names_of_states[signal])
        return found

    def _named(self, bits: tuple) -> str:
        names = self._spelled(bits)
        return signal_name(names[0]) if len(names) == 1 and names[0].startswith(signal_name(names[0]) + " [") else names[0] if len(names) == 1 else ""

    def _first_value(self, bits: list[int]) -> str:
        """As the code writes it, when the whole signal has one."""
        for net in self._raw["netnames"].values():
            if net["bits"] == bits and (value := str(net.get("attributes", {}).get("init", ""))):
                return value[-len(bits):]
        return ""

    def _state_names(self, signal: str, machine: Machine, read_text: Callable[[str], str | None], files: Collection[str]) -> dict[int, str]:
        """Those a language gives to the netlist, else those of the code where the signal is declared."""
        net = {"attributes": {}, **self._raw["netnames"].get(signal, {})}
        listed = {key.removeprefix("enum_value_"): str(name).removeprefix("\\") for key, name in net["attributes"].items() if key.startswith("enum_value_")}
        if listed and all(set(value) <= {"0", "1"} for value in listed):
            return {int(value, 2): name for value, name in listed.items()}
        if self._language == PYTHON:
            path, _line = place_of(self._raw)
            return amaranth_state_names(read_text(path) or "", len(machine.states)) if path else {}
        path, _line = place_of(net)
        code = read_text(path) or "" if path else ""
        return state_names(code, signal) or state_names(code, signal, shared_code(path, files, read_text)) if code else {}

    def _read_outside(self, box: int) -> set[int]:
        return {bit for bit, readers in self._readers.items() if any(reader != box for reader in readers)}

    def _is_vhdl(self, key: str) -> bool:
        """In a design of both languages, what GHDL made of it is a file of Candide's."""
        made = str(self._modules.get(key, {"attributes": {}})["attributes"].get("src", "")).startswith(f"{FOLDER}/")
        return self._language == VHDL or (self._language == MIXED and made)

    def _title(self, key: str) -> str:
        name = self._modules[key]["attributes"].get("hdlname", key) if key in self._modules else key
        if self._language == PYTHON:
            return self._last_part(name)
        return _GHDL_MODULE.sub("", name) if self._is_vhdl(key) else name

    def _last_part(self, name: str) -> str:
        """Amaranth names a module after all those that hold it, Top.uart.tx; so does LiteX, Top__uart__tx."""
        held = [len(key) + len(mark) for key in self._modules for mark in (".", "__") if name.startswith(key + mark)]
        return name[max(held, default=0):]

    # The names

    def _names_of_bits(self) -> dict[int, tuple[str, int, int]]:
        """Each bit's wire, its place in it and the wire's width: a port rather than a wire, the widest one."""
        found: dict[int, tuple[str, int, int]] = {}
        nets = [(name, net["bits"]) for name, net in self._raw["netnames"].items() if not net["hide_name"]]
        nets = [(name, bits) for name, bits in nets if not (self._vhdl and _GHDL_WIRE.fullmatch(name))]
        ports = self._raw["ports"]
        for name, bits in sorted(nets, key=lambda net: (net[0] not in ports, -len(net[1]))):
            self._name(found, name, bits)
        for name, port in ports.items():
            self._name(found, name, port["bits"])
        for cell in self._raw["cells"].values():
            if not _is_logic(cell):
                for pin, bits in cell["connections"].items():
                    self._name(found, pin, bits)
        return found

    @staticmethod
    def _name(found: dict, name: str, bits: list) -> None:
        for place, bit in enumerate(bits):
            if isinstance(bit, int):
                found.setdefault(bit, (name, place, len(bits)))

    def _spelled(self, bits: Iterable[int]) -> tuple[str, ...]:
        """count [8] for a whole bus, count[7:4] for a part of it."""
        places: dict[tuple[str, int], set[int]] = {}
        for bit in bits:
            if bit in self._names:
                name, place, width = self._names[bit]
                places.setdefault((name, width), set()).add(place)
        return tuple(_part(name, width, sorted(which)) for (name, width), which in places.items())

    def _bits_named(self, named: Callable[[str], bool]) -> set[int]:
        return {bit for bit, (name, _, width) in self._names.items() if width == 1 and named(name)}

    def _names_everywhere(self) -> tuple[str, ...]:
        return self._spelled(sorted(self._everywhere))

    # The boxes

    def _add_edges(self) -> None:
        for wanted, kind in (("input", "input"), ("output", "output"), ("inout", "output")):
            for name, port in self._raw["ports"].items():
                if port["direction"] == wanted and not set(port["bits"]) <= self._everywhere - self._drawn_too:
                    self._boxes.append(Box(name, kind, str(Port(name, "", len(port["bits"])))))
                    self._connect(port["bits"], self._drivers if kind == "input" else self._readers)

    def _add_block(self, name: str, cell: dict) -> None:
        known, kind = cell.get("port_directions"), "module" if cell["type"] in self._modules else "outside"
        path, line = place_of(cell)
        ports, as_data = [], self._clocks.data_pins(cell)
        self._boxes.append(Box(name, kind))
        for pin, bits in cell["connections"].items():
            direction = _DIRECTIONS[known[pin]] if known else "in" if self._are_driven(bits) else "out"
            ports.append(Port(pin, direction, self._width(cell["type"], pin, bits), self._clock_of(pin, bits)))
            if direction == "in":
                self._connect(bits, self._readers, as_data=pin in as_data)
            else:
                self._connect(bits, self._drivers)
        module = cell["type"] if kind == "module" else ""
        self._boxes[-1] = Box(name, kind, self._title(cell["type"]), module, tuple(ports), (), path, line)

    def _width(self, module: str, pin: str, bits: list) -> int:
        """The module's own: nothing may be wired to it."""
        port = self._modules.get(module, {"ports": {}})["ports"].get(pin, {"bits": ()})
        return max(len(bits), len(port["bits"]))

    def _are_driven(self, bits: list) -> bool:
        return any(not isinstance(bit, int) or bit in self._drivers or bit in self._from_outside for bit in bits)

    def _clock_of(self, pin: str, bits: list) -> str:
        if len(bits) != 1 or bits[0] not in self._everywhere:
            return ""
        (name,) = self._spelled(bits) or ("",)
        return "" if name == pin else name

    def _add_logic(self, cells: list[dict]) -> None:
        groups = _wired_together(cells, self._everywhere)
        if len(groups) > MOST_LOGIC:
            groups = [cells]
        for number, group in enumerate(groups, 1):
            path, line = next(filter(lambda place: place[0], map(place_of, group)), ("", 0))
            registers = self._spelled(bit for cell in group if is_register(cell) for bit in cell["connections"].get("Q", ()))
            name = "logic" if number == 1 else f"logic {number}"
            inside = f"{self._key}/{name}" if len(group) <= MOST_PARTS else ""
            self._logic[len(self._boxes)] = group
            self._boxes.append(Box(name, "logic", module=inside, registers=registers, path=path, line=line))
            for cell in group:
                as_data = self._clocks.data_pins(cell)
                for pin, bits in cell["connections"].items():
                    if cell["port_directions"][pin] == "input":
                        self._connect(bits, self._readers, as_data=pin in as_data)
                self._connect(bits_of(cell, "output"), self._drivers)

    def _connect(self, bits: Iterable, ends: dict[int, list[int]], as_data: bool = True) -> None:
        """`as_data`: False where a clock is a clock, which is not drawn."""
        box, hidden = len(self._boxes) - 1, self._everywhere - self._drawn_too if as_data else self._everywhere
        for bit in bits:
            if isinstance(bit, int) and bit not in hidden and box not in ends[bit]:
                ends[bit].append(box)

    def _wires(self) -> Iterable[Wire]:
        carried: dict[tuple[int, int], list[int]] = defaultdict(list)
        for bit, sources in self._drivers.items():
            for source in sources:
                for target in self._readers.get(bit, ()):
                    if source != target:
                        carried[source, target].append(bit)
        return [Wire(source, target, self._spelled(bits)) for (source, target), bits in sorted(carried.items())]


def _is_logic(cell: dict) -> bool:
    return cell["type"].startswith("$") and not cell["type"].startswith("$paramod")


def _ports_of(module: dict) -> Iterable[Port]:
    return [Port(name, _DIRECTIONS[port["direction"]], len(port["bits"])) for name, port in module["ports"].items()]


def _names_a_clock(name: str) -> bool:
    return any(_CLOCK_WORD.fullmatch(word) for word in name.split("_"))


def _names_a_reset(name: str) -> bool:
    return any(_RESET_WORD.fullmatch(word) for word in name.split("_"))


def _part(name: str, width: int, places: list[int]) -> str:
    if len(places) == width:
        return str(Port(name, "", width))
    first, last = places[0], places[-1]
    if last - first + 1 != len(places):
        return f"{len(places)} bits of {name}"
    return f"{name}[{first}]" if first == last else f"{name}[{last}:{first}]"


def _wired_together(cells: list[dict], everywhere: set[int]) -> list[list[dict]]:
    """The cells in groups: one that drives another is in its group."""
    driver = {bit: number for number, cell in enumerate(cells) for bit in bits_of(cell, "output") if isinstance(bit, int)}
    group = list(range(len(cells)))

    def first(number: int) -> int:
        while group[number] != number:
            group[number] = number = group[group[number]]
        return number

    for number, cell in enumerate(cells):
        for bit in bits_of(cell, "input"):
            if bit in driver and bit not in everywhere:
                a, b = sorted((first(number), first(driver[bit])))
                group[b] = a
    found: dict[int, list[dict]] = defaultdict(list)
    for number, cell in enumerate(cells):
        found[first(number)].append(cell)
    return list(found.values())


def blocks_text(design: Design, name: str) -> str:
    """One module as agents read it."""
    key = design.named(name)
    module = design.modules[key]
    lines = [module.title, *_ports_text(module.ports, "  ")]
    if module.everywhere:
        lines.append(f"everywhere, so not among the wires: {module.everywhere_text()}")
    lines.append("boxes")
    for box in module.boxes:
        if box.kind in ("module", "outside", "logic"):
            lines += [_box_text(box), *_ports_text(box.ports, "    ")]
            lines += [f"    registers  {', '.join(box.registers)}"] if box.registers else []
    lines.append("wires")
    lines += [f"  {module.boxes[wire.source].name} -> {module.boxes[wire.target].name}: {', '.join(wire.names)}" for wire in module.wires]
    for machine in (states for at, states in design.machines.items() if at.startswith(f"{key}/")):
        lines += [f"states of {machine.title}: {', '.join(_state_text(box) for box in machine.boxes)}"]
        lines += [f"  {_change_text(machine, wire)}" for wire in machine.wires] + [f"  {each}" for each in machine.everywhere]
    lines.append("modules: " + ", ".join(sorted({each.title for each in design.modules.values()})))
    return "\n".join(lines)


def _state_text(state: Box) -> str:
    return f"{state.name} ({state.title})" if state.title else state.name


def _change_text(machine: Module, wire: Wire) -> str:
    return f"{machine.boxes[wire.source].name} -> {machine.boxes[wire.target].name}: {wire.names[0] if wire.names else 'always'}"


def _box_text(box: Box) -> str:
    said = [box.title, "a block of the chip" if box.kind == "outside" else "", f"{box.path}:{box.line + 1}" if box.path else ""]
    return f"  {box.name}: {', '.join(filter(None, said))}"


def _ports_text(ports: Iterable[Port], indent: str) -> list[str]:
    ports = list(ports)
    sides = [(way, [str(port) for port in ports if port.direction == way]) for way in ("in", "out", "inout")]
    return [f"{indent}{way:<4} {', '.join(names)}" for way, names in sides if names]
