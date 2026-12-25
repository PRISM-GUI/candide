"""The state machines of a design: a register whose next value is always itself or a constant, chosen by what it is now. Its states and
what leads from one to the other, from the cells Yosys has before it maps them. Yosys's own fsm_detect leaves out most of them: it looks
for those worth another encoding. Pure."""

from __future__ import annotations

import itertools
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from candide.plugins.hdl_netlist import is_register, place_of

_MOST_STATES = 64
_MOST_WAYS = 400  # out of one state
_MOST_LETTERS = 60  # of a condition
_WIDTHS = range(2, 17)
_TRUTH = {"$logic_not", "$logic_and", "$logic_or", "$reduce_or", "$reduce_bool", "$reduce_and"}
_OF_ONE_BIT = {"$not", "$and", "$or", "$xor"}

Bits = tuple  # of numbers, for wires, and of "0", "1", "x"
Drivers = dict[int, tuple[dict, int]]
_LONGEST_MACHINE = 2000  # lines
_MOST_DIGITS = 256  # of a constant: those counted from it are as large
_CONSTANTS = re.compile(r"\b(?:localparam|parameter)\b")


@dataclass(frozen=True)
class State:
    value: int
    first: bool  # the one it starts in, or a reset brings back


@dataclass(frozen=True)
class Change:
    source: int  # a value
    target: int
    when: str  # "" for always


@dataclass(frozen=True)
class Machine:
    states: tuple[State, ...]
    changes: tuple[Change, ...]
    anywhere: tuple[Change, ...]  # those of every state, a reset mostly; their source says nothing
    path: str
    line: int


class _NotOne(Exception):
    pass


def drivers_of(cells: Iterable[dict]) -> Drivers:
    """The cell that gives each wire, and which of its wires that is; registers are left out."""
    return {
        bit: (cell, place) for cell in cells if not is_register(cell) for place, bit in enumerate(cell["connections"].get("Y", ())) if isinstance(bit, int)
    }


def machine_of(register: dict, drivers: Drivers, named: Callable[[Bits], str], started: str = "") -> Machine | None:
    """The one this register keeps the state of. `named`: what the code calls these wires, or ""; `started`: its first value, as bits."""
    width = len(register["connections"].get("Q", ()))
    if not is_register(register) or width not in _WIDTHS or "EN" in register["connections"]:
        return None
    try:
        return _Reader(register, drivers, named).machine(started)
    except (_NotOne, RecursionError):
        return None


class _Reader:
    def __init__(self, register: dict, drivers: Drivers, named: Callable[[Bits], str]):
        self._register, self._named = register, named
        self._now, self._next = tuple(register["connections"]["Q"]), tuple(register["connections"]["D"])
        self._driver = drivers
        self._known: dict[int, str] = {}  # the wires that are 0 or 1 in the state looked at
        self._said: dict[int, str] = {}  # each condition, in that state

    def machine(self, started: str) -> Machine:
        first = {_number(value) for value in (started, _reset_value(self._register)) if value} - {None}
        waiting, ways = sorted(self._constants(self._next) | first), {}
        while waiting:
            if (state := waiting.pop()) in ways:
                continue
            if len(ways) == _MOST_STATES:
                raise _NotOne
            ways[state] = self._ways_out(state)
            waiting += [target for _, target in ways[state]]
        anywhere = set.intersection(*(set(each) for each in ways.values())) if len(ways) > 1 else set()
        # Which way it goes must depend on what it is now, or it only keeps one of a few values.
        if len(ways) < 2 or all(set(each) - {((), state)} <= anywhere for state, each in ways.items()):
            raise _NotOne
        never = {f"not {conditions[0]}" for conditions, _ in anywhere if len(conditions) == 1}
        changes = [
            Change(state, target, when)
            for state in sorted(ways)
            for target, when in _joined([(conditions, target) for conditions, target in ways[state] if (conditions, target) not in anywhere], never)
            if target != state
        ]
        if not changes:
            raise _NotOne
        first |= {target for _, target in anywhere} if len({target for _, target in anywhere}) == 1 else set()
        everywhere = tuple(Change(target, target, when) for target, when in _joined(sorted(anywhere), set()))
        return Machine(tuple(State(state, state in first) for state in sorted(ways)), tuple(changes), everywhere, *place_of(self._register))

    def _ways_out(self, state: int) -> list[tuple[tuple[str, ...], int]]:
        self._known = {bit: str(state >> place & 1) for place, bit in enumerate(self._now) if isinstance(bit, int)}
        self._said = {}
        found = []
        for conditions, value in self._ways(self._next):
            if (number := _number("".join(reversed(value)))) is None:
                raise _NotOne
            found.append((conditions, number))
            if len(found) > _MOST_WAYS:
                raise _NotOne
        return found

    def _constants(self, bits: Bits) -> set[int]:
        """Those the next value may be, whatever chooses."""
        if all(isinstance(bit, str) for bit in bits):
            number = _number("".join(reversed(bits)))
            return set() if number is None else {number}
        if bits == self._now:
            return set()
        cell, places = self._chooser(bits)
        return set().union(*(self._constants(each) for each in _choices(cell, places, bits)))

    def _ways(self, bits: Bits) -> Iterable[tuple[tuple[str, ...], Bits]]:
        bits = self._folded(bits)
        if all(isinstance(bit, str) for bit in bits):
            yield (), bits
            return
        cell, places = self._chooser(bits)
        otherwise, *chosen = _choices(cell, places, bits)
        refused: tuple[str, ...] = ()
        for place, value in enumerate(chosen):
            if (when := self._truth(cell["connections"]["S"][place])) == "0":
                continue
            taken = () if when == "1" else (when,)
            yield from ((_together(refused, taken, more), last) for more, last in self._ways(value))
            if when == "1":
                return
            refused = (*refused, _negated(when))
        yield from ((_together(refused, more), last) for more, last in self._ways(otherwise))

    def _chooser(self, bits: Bits) -> tuple[dict, list]:
        """The one choice that all the wires among `bits` come from."""
        drivers = [self._driver.get(bit) if isinstance(bit, int) else None for bit in bits]
        cells = {id(driver[0]): driver[0] for driver in drivers if driver}
        wires = sum(isinstance(bit, int) for bit in bits)
        if len(cells) != 1 or sum(driver is not None for driver in drivers) != wires:
            raise _NotOne
        (cell,) = cells.values()
        if cell["type"] not in ("$mux", "$pmux"):
            raise _NotOne
        return cell, [driver and driver[1] for driver in drivers]

    def _folded(self, bits: Iterable) -> Bits:
        return tuple(self._known.get(bit, bit) for bit in bits)

    def _valued(self, bits: Iterable) -> Bits:
        """Those that a condition decides too: GHDL compares all the tests of a `case` at once with a pattern."""
        return tuple(said if isinstance(bit, int) and (said := self._truth(bit)) in ("0", "1") else bit for bit in self._folded(bits))

    # Conditions

    def _truth(self, bit) -> str:
        """"0", "1", or what the code calls it."""
        bit = self._known.get(bit, bit)
        if isinstance(bit, str):
            return bit if bit in "01" else "0"
        if bit not in self._said:
            self._said[bit] = self._condition(bit)
        return self._said[bit]

    def _condition(self, bit: int) -> str:
        cell, place = self._driver.get(bit, (None, 0))
        said = self._result(cell, place) if cell else ""
        return said if said in ("0", "1") else self._named((bit,)) or said or "a condition"

    def _result(self, cell: dict, place: int) -> str:
        pins, kind = cell["connections"], cell["type"]
        if kind in ("$eq", "$ne", "$eqx", "$nex"):
            return self._compared(self._valued(pins["A"]), self._valued(pins["B"]), kind.startswith("$eq"))
        if kind == "$mux" and (when := self._truth(pins["S"][0])) in ("0", "1"):
            return self._truth(pins["B" if when == "1" else "A"][place])
        if kind in _OF_ONE_BIT and len(pins["Y"]) == 1:
            given = [self._truth(pins[pin][0]) for pin in ("A", "B") if pin in pins]
        elif kind in _TRUTH:
            given = [self._any(self._valued(pins[pin]), kind == "$reduce_and") for pin in ("A", "B") if pin in pins]
        else:
            return ""
        return _combined(kind, given)

    def _any(self, bits: Bits, all_of_them: bool) -> str:
        if len(bits) == 1:
            return self._truth(bits[0])
        end = "0" if all_of_them else "1"
        if end in bits:
            return end
        if all(isinstance(bit, str) for bit in bits):
            return "1" if all_of_them else "0"
        name = self._named(tuple(bit for bit in bits if isinstance(bit, int)))
        return f"{name} {'all 1' if all_of_them else 'not 0'}" if name else ""

    def _compared(self, one: Bits, other: Bits, equal: bool) -> str:
        width = max(len(one), len(other))
        one, other = ((*bits, *("0",) * (width - len(bits))) for bits in (one, other))
        if any(a != b and isinstance(a, str) and isinstance(b, str) for a, b in zip(one, other)):
            return "0" if equal else "1"
        if one == other:
            return "1" if equal else "0"
        sides = [self._side(bits) for bits in (one, other)]
        return f"{sides[0]} {'=' if equal else '\u2260'} {sides[1]}" if all(sides) else ""

    def _side(self, bits: Bits) -> str:
        if all(isinstance(bit, str) for bit in bits):
            number = _number("".join(reversed(bits)))
            return "" if number is None else str(number)
        return self._named(tuple(bit for bit in bits if isinstance(bit, int)))


def _choices(cell: dict, places: list, bits: Bits) -> list[Bits]:
    """What each input of the choice gives in the place of `bits`; the first is for when nothing is chosen."""
    pins = cell["connections"]
    width = len(pins["Y"])
    inputs = [pins["A"], *(pins["B"][at:at + width] for at in range(0, len(pins["B"]), width))]
    return [tuple(bit if place is None else given[place] for bit, place in zip(bits, places)) for given in inputs]


def _combined(kind: str, given: list[str]) -> str:
    if not all(given):
        # One that is not known does not matter when the other decides.
        if kind.endswith("and") and "0" in given:
            return "0"
        return "1" if kind.endswith("or") and "1" in given and kind != "$xor" else ""
    if kind in ("$not", "$logic_not"):
        return _negated(given[0])
    if len(given) == 1:
        return given[0]
    if kind == "$xor":
        return str(int(given[0] != given[1])) if set(given) <= {"0", "1"} else ""
    word, end = ("and", "0") if kind.endswith("and") else ("or", "1")
    if end in given:
        return end
    left = [each for each in given if each not in ("0", "1")]
    return f" {word} ".join(f"({each})" if " and " in each or " or " in each else each for each in left) or given[0]


def _negated(when: str) -> str:
    if when in ("0", "1"):
        return "10"[int(when)]
    if " and " in when or " or " in when:
        return f"not ({when})"
    if match := re.fullmatch(r"(.+) (=|\u2260) (\S+)", when):
        return f"{match[1]} {'\u2260' if match[2] == '=' else '='} {match[3]}"
    return when.removeprefix("not ") if when.startswith("not ") else f"not {when}"


def _together(*conditions: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(each for some in conditions for each in some))


def _joined(ways: list[tuple[tuple[str, ...], int]], never: set[str]) -> list[tuple[int, str]]:
    """Each target once, with all that leads to it."""
    found: dict[int, list[str]] = defaultdict(list)
    for conditions, target in ways:
        found[target].append(" and ".join(each for each in conditions if each not in never))
    return [(target, "" if "" in each else _cut(" or ".join(dict.fromkeys(each)))) for target, each in found.items()]


def _cut(text: str) -> str:
    return text if len(text) <= _MOST_LETTERS else text[:_MOST_LETTERS - 1] + "\u2026"


def _number(bits: str) -> int | None:
    return int(bits, 2) if bits and set(bits) <= {"0", "1"} else None


def _reset_value(register: dict) -> str:
    parameters = register.get("parameters", {})
    return next((str(parameters[name]) for name in ("ARST_VALUE", "SRST_VALUE") if name in parameters), "")


def state_names(code: str, signal: str, shared: str = "") -> dict[int, str]:
    """What the code calls the values of a signal: the names of its VHDL type, in their order, as GHDL numbers them, or those of the
    Verilog constants it is compared with and set to. `shared`: the packages and included files it takes names from. The code may be
    anybody's: each part of it is looked at once."""
    statements, others = _statements(code), _statements(shared)
    if kind := next(filter(None, (_type_said(statement, signal.lower()) for statement in statements)), ""):
        return next(filter(None, (_values_listed(statement, kind) for statement in statements + others)), {})
    used = _names_used(re.sub(r"\b\w+::", "", "".join(f"{statement};" for statement in statements)), re.escape(signal))
    values = _verilog_constants(others) | _verilog_constants(statements)
    return {values[name]: name for name in sorted(used & set(values), reverse=True) if values[name] is not None}


def _statements(code: str) -> list[str]:
    return re.sub(r"(?:--|//)[^\n]*", "", code).split(";")


def _verilog_constants(statements: list[str]) -> dict[str, int | None]:
    constants = [statement[match.start():] + ";" for statement in statements if (match := _CONSTANTS.search(statement))]
    written = {name: _verilog_number(value) for name, value in re.findall(r"\b([A-Za-z_]\w*)\s*=\s*([\w']+)\s*[,;)]", "\n".join(constants))}
    listed = (statement[match.end():].partition("{")[2].partition("}")[0] for statement in statements if (match := re.search(r"\benum\b", statement)))
    return written | {name: value for names in listed for name, value in _counted(names)}


def _counted(names: str) -> Iterator[tuple[str, int | None]]:
    """Of an enumeration: one without a value is one more than the one before it."""
    value: int | None = -1
    for each in names.split(","):
        name, given, said = each.partition("=")
        value = _verilog_number(said.strip()) if given else None if value is None else value + 1
        if re.fullmatch(r"[A-Za-z_]\w*", name := name.strip()):
            yield name, value
        else:
            value = None  # one that stands for several, as STEP[4]


def _type_said(statement: str, signal: str) -> str:
    """In VHDL: "signal state, other : kind"."""
    parts = statement.split(":")
    for before, after in zip(parts, parts[1:]):
        declared = re.split(r"\b(?:signal|variable)\b", before.lower())
        if len(declared) > 1 and signal in map(str.strip, declared[-1].split(",")) and (kind := re.match(r"\s*(\w+)", after)):
            return kind[1]
    return ""


def _values_listed(statement: str, kind: str) -> dict[int, str]:
    """In VHDL: "type kind is (idle, run)"."""
    found = re.search(rf"\btype\s+{kind}\s+is\s*\(", statement, re.IGNORECASE)
    listed, closed, _ = statement[found.end():].partition(")") if found else ("", "", "")
    return dict(enumerate(map(str.strip, listed.split(",")))) if closed else {}


def _names_used(code: str, signal: str) -> set[str]:
    """What the signal is compared with or set to, and the labels of its cases."""
    used = set(re.findall(rf"\b{signal}\s*(?:<=|==|!=|=)\s*(?:#\d+\s*)?([A-Za-z_]\w*)", code))
    for piece in re.split(r"\bendcase\b", code)[:-1]:
        for cases in re.split(rf"\bcase[xz]?\s*\(\s*{signal}\s*\)", piece)[1:]:
            used |= set(re.findall(r"\b([A-Za-z_]\w*)\s*(?=:|,)", cases))
    return used


def amaranth_state_names(code: str, count: int) -> dict[int, str]:
    """Those of the one machine in the code of a module with that many states: the netlist does not say which it is. Amaranth numbers its
    states in the order they are first named."""
    lines = code.splitlines()
    found = {_states_named(lines[at:at + _LONGEST_MACHINE]) for at, line in enumerate(lines) if re.search(r"\.FSM\(", line)}
    fitting = [names for names in found if len(names) == count]
    return dict(enumerate(fitting[0])) if len(fitting) == 1 else {}


def _states_named(lines: list[str]) -> tuple[str, ...]:
    """In the block that the first line opens."""
    margin = lambda line: len(line) - len(line.lstrip())
    inside = itertools.takewhile(lambda line: not line.strip() or margin(line) > margin(lines[0]), lines[1:_LONGEST_MACHINE])
    return tuple(dict.fromkeys(re.findall(r"(?:\.State\(|\.next\s*=\s*)\s*[\"']([^\"']+)[\"']", "\n".join(inside))))


def _verilog_number(text: str) -> int | None:
    match = re.fullmatch(r"(?:\d*'[sS]?([bBoOdDhH]))?([0-9a-fA-F_]+)", text)
    if match is None or len(match[2]) > _MOST_DIGITS:
        return None
    try:
        return int(match[2].replace("_", ""), {"b": 2, "o": 8, "d": 10, "h": 16}[(match[1] or "d").lower()])
    except ValueError:
        return None
