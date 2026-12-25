"""The logic of a module as a schematic: a register, a choice, a sum or a memory a box, from the cells Yosys has before it maps them to
a chip (https://yosyshq.readthedocs.io/projects/yosys/en/latest/cell_index.html). Pure."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import replace

from candide.plugins.hdl_netlist import CLOCK_PINS, Box, Module, Port, Wire, bits_of, is_register, place_of, signal_name
from candide.plugins.hdl_states import Machine

MOST_PARTS = 3000  # more could not be read, and would take long to draw
_OPERATORS = {
    "add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "mod", "pow": "power", "neg": "negate", "eq": "=", "eqx": "=", "ne": "\u2260", "nex": "\u2260",
    "lt": "<", "le": "\u2264", "gt": ">", "ge": "\u2265", "and": "and", "or": "or", "xor": "xor", "xnor": "xnor", "not": "not",
    "logic_and": "and", "logic_or": "or", "logic_not": "not", "reduce_and": "all bits", "reduce_or": "any bit", "reduce_bool": "is not 0",
    "reduce_xor": "parity", "reduce_xnor": "even parity", "shl": "shift left", "sshl": "shift left", "shr": "shift right",
    "sshr": "shift right, signed", "shift": "shift", "shiftx": "pick bits", "mux": "choice", "pmux": "choice", "tribuf": "tristate",
}
_SIGNS = {"eq": "=", "eqx": "=", "ne": "\u2260", "nex": "\u2260", "lt": "<", "le": "\u2264", "gt": ">", "ge": "\u2265", "logic_not": "=", "reduce_bool": "\u2260"}
_OF_A_CHOICE = {"A": "otherwise", "B": "if chosen", "S": "chosen by", "Y": "out"}
_OF_A_REGISTER = {"CLK": "clock", "D": "next", "Q": "value", "EN": "enable", "ARST": "reset", "SRST": "reset", "ALOAD": "load", "AD": "loaded"}
_WHEN_LOW = {"EN": "EN_POLARITY", "ARST": "ARST_POLARITY", "SRST": "SRST_POLARITY"}

Spelled = Callable[[Iterable[int]], tuple[str, ...]]


def schematic(
    title: str, cells: list[dict], spelled: Spelled, everywhere: set[int], read_outside: set[int], states_of: Callable[[str], str] = lambda _name: "",
    called: Callable[[str, int], str] = lambda _signal, value: str(value),
) -> Module:
    """`spelled`: the names of some bits; `everywhere`: the clocks and resets, said in the boxes; `read_outside`: the bits that others read;
    `states_of`: the key of the states a register of that name keeps, or ""; `called`: the name the code gives a value of a signal, or its number."""
    cells = _without_widening(cells)
    tests = _tests(cells, spelled, called, read_outside)
    cells = [cell for cell in cells if not _is_said(cell, tests)]
    boxes = [_with_states(_part(cell, spelled, everywhere, tests), states_of) for cell in cells]
    drivers = {bit: number for number, cell in enumerate(cells) for bit in bits_of(cell, "output") if isinstance(bit, int)}
    readers: dict[int, set[int]] = defaultdict(set)
    for number, cell in enumerate(cells):
        for pin, bits in cell["connections"].items():
            if cell["port_directions"][pin] == "input" and pin not in CLOCK_PINS:
                for bit in bits:
                    if isinstance(bit, int) and bit not in everywhere and bit not in tests:
                        readers[bit].add(number)
    for names, bits in _by_signal((bit for bit in readers if bit not in drivers), spelled):
        boxes.append(Box(signal_name(names[0]), "input", names[0]))
        drivers.update(dict.fromkeys(bits, len(boxes) - 1))
    for names, bits in _by_signal((bit for bit in drivers if bit in read_outside and bit not in everywhere), spelled):
        boxes.append(Box(signal_name(names[0]), "output", names[0]))
        for bit in bits:
            readers[bit].add(len(boxes) - 1)
    return Module(title, (), tuple(boxes), tuple(_wires(drivers, readers, spelled)), spelled(sorted(everywhere & _read_by(cells))))


def _without_widening(cells: list[dict]) -> list[dict]:
    """A `$pos` gives a number more bits: what reads it reads the number."""
    same = {}
    for cell in cells:
        if cell["type"] == "$pos":
            given, made = cell["connections"]["A"], cell["connections"]["Y"]
            more = given[-1] if str(cell.get("parameters", {}).get("A_SIGNED", "0")).endswith("1") else "0"
            same.update(zip(made, [*given, *[more] * (len(made) - len(given))]))
    if not same:
        return cells

    def last(bit):
        while bit in same:
            bit = same[bit]
        return bit

    return [
        {**cell, "connections": {pin: [last(bit) for bit in bits] if cell["port_directions"][pin] == "input" else bits for pin, bits in cell["connections"].items()}}
        for cell in cells if cell["type"] != "$pos"
    ]


def _tests(cells: list[dict], spelled: Spelled, called: Callable[[str, int], str], read_outside: set[int]) -> dict[int, str]:
    """What only compares a signal with a constant, "state = 2", and has no name in the code, by the wire it gives: said where it is used,
    or most of the boxes would be these."""
    found = {}
    for cell in cells:
        pins, kind = cell["connections"], cell["type"].removeprefix("$")
        if kind not in _SIGNS or len(pins["Y"]) != 1 or spelled(pins["Y"]) or pins["Y"][0] in read_outside:
            continue
        given, against = (pins["A"], _constant(pins["B"])) if "B" in pins else (pins["A"], "0")
        names = spelled(_wires_in(given))
        if against.isdigit() and len(names) == 1 and len(_wires_in(given)) == len(given):
            signal = signal_name(names[0])
            whole = names[0] in (signal, f"{signal} [{len(given)}]")
            found[pins["Y"][0]] = f"{signal if whole else names[0]} {_SIGNS[kind]} {called(signal, int(against)) if whole else against}"
    return found


def _is_said(cell: dict, tests: dict[int, str]) -> bool:
    return cell["connections"].get("Y", [None])[0] in tests


def _with_states(box: Box, states_of: Callable[[str], str]) -> Box:
    key = states_of(box.name) if box.kind == "register" else ""
    return replace(box, module=key, title="state machine") if key else box


def states_module(signal: str, machine: Machine, names: dict[int, str]) -> Module:
    """Its states as boxes, a wire for what leads from one to the other."""
    place = {state.value: number for number, state in enumerate(machine.states)}
    called = lambda value: names.get(value, str(value))
    boxes = tuple(
        Box(called(state.value), "state", ", ".join(filter(None, [str(state.value) if state.value in names else "", "first" if state.first else ""])), path=machine.path, line=machine.line)
        for state in machine.states
    )
    wires = tuple(Wire(place[change.source], place[change.target], (change.when,) if change.when else ()) for change in machine.changes)
    anywhere = tuple(f"{change.when or 'always'} leads to {called(change.target)} from everywhere" for change in machine.anywhere)
    return Module(signal, (), boxes, wires, anywhere)


def _by_signal(bits: Iterable[int], spelled: Spelled) -> list[tuple[tuple[str, ...], list[int]]]:
    """The bits by the signal they are of; those without a name are left out."""
    found: dict[str, list[int]] = defaultdict(list)
    for bit in sorted(bits):
        if names := spelled((bit,)):
            found[signal_name(names[0])].append(bit)
    return [(spelled(each), each) for each in found.values()]


def _read_by(cells: list[dict]) -> set[int]:
    return {bit for cell in cells for bit in bits_of(cell, "input") if isinstance(bit, int)}


def _wires(drivers: dict[int, int], readers: dict[int, set[int]], spelled: Spelled) -> list[Wire]:
    carried: dict[tuple[int, int], list[int]] = defaultdict(list)
    for bit, source in sorted(drivers.items()):
        for target in readers.get(bit, ()):
            carried[source, target].append(bit)
    return [Wire(source, target, spelled(bits)) for (source, target), bits in sorted(carried.items())]


def _part(cell: dict, spelled: Spelled, everywhere: set[int], tests: dict[int, str]) -> Box:
    path, line = place_of(cell)
    kind = cell["type"].removeprefix("$")
    if is_register(cell):
        value = cell["connections"].get("Q", ())
        name = ", ".join(spelled(_wires_in(value))) or _bits_text(len(value))
        return Box(name, "register", "latch" if "latch" in kind else "register", ports=_ports(cell, _OF_A_REGISTER, spelled, everywhere, tests), path=path, line=line)
    if kind.startswith("mem"):
        said = str(cell.get("parameters", {}).get("MEMID", "")).removeprefix("\\")
        return Box(said or "memory", "memory", kind.replace("_v2", ""), path=path, line=line)
    out = _bits_text(len(cell["connections"].get("Y", ())))
    names = _OF_A_CHOICE if kind in ("mux", "pmux") else {}
    said = "is 0" if kind == "logic_not" and len(cell["connections"]["A"]) > 1 else _OPERATORS.get(kind, kind)
    return Box(said, "choice" if names else "operator", out, ports=_ports(cell, names, spelled, everywhere, tests), path=path, line=line)


def _bits_text(count: int) -> str:
    return "1 bit" if count == 1 else f"{count} bits"


def _wires_in(bits: Iterable) -> list[int]:
    return [bit for bit in bits if isinstance(bit, int)]


def _ports(cell: dict, words: dict[str, str], spelled: Spelled, everywhere: set[int], tests: dict[int, str]) -> tuple[Port, ...]:
    """What is read, with the constants and the clocks, which have no wire."""
    found = []
    for pin, bits in cell["connections"].items():
        if cell["port_directions"][pin] == "input":
            low = _WHEN_LOW.get(pin) and str(cell.get("parameters", {}).get(_WHEN_LOW[pin], "1")).endswith("0")
            name = words.get(pin, pin) + (" when low" if low else "")
            if not tests.keys().isdisjoint(bits):
                named = [tests.get(bit) or ", ".join(spelled((bit,))) or "?" for bit in _wires_in(bits)]
                found.append(Port(f"{name}: {', '.join(named)}", "in", 1))
                continue
            said = _constant(bits) or (", ".join(spelled(bits)) if set(bits) <= everywhere else "")
            found.append(Port(f"{name} = {said}", "in", 1) if said else Port(name, "in", len(bits)))
    return tuple(found)


def _constant(bits: list) -> str:
    """"5" for the bits 101, "1-" when one does not matter; "" when a wire is among them."""
    if any(isinstance(bit, int) for bit in bits):
        return ""
    said = "".join(reversed(bits))
    return str(int(said, 2)) if said and set(said) <= {"0", "1"} else said.replace("x", "-")
