"""A system on a chip as LiteX describes it in `csr.json`: the processor, the memories and the peripherals with their registers, and
where each is in the processor's addresses. Pure."""

from __future__ import annotations

import json
from dataclasses import dataclass

_MOST = 10_000  # peripherals, registers or memories: a file nobody wrote by hand
_UNITS = ((1 << 30, "GB"), (1 << 20, "MB"), (1 << 10, "KB"))


@dataclass(frozen=True)
class Memory:
    name: str
    base: int
    size: int
    cached: bool


@dataclass(frozen=True)
class Register:
    name: str
    address: int
    words: int
    read_only: bool


@dataclass(frozen=True)
class Peripheral:
    name: str
    made_by: str  # its class; "" when LiteX does not say
    base: int
    registers: tuple[Register, ...]
    interrupt: int | None


@dataclass(frozen=True)
class Soc:
    processor: str  # "vexriscv standard"; "" for a system without one
    frequency: int  # in Hz, 0 when it is not said
    memories: tuple[Memory, ...]  # by address
    peripherals: tuple[Peripheral, ...]  # by address


def read_soc(text: str) -> Soc:
    """ValueError when it is not such a file."""
    said = json.loads(text)
    if not isinstance(said, dict) or not isinstance(said.get("csr_bases"), dict):
        raise ValueError("this is no csr.json of LiteX")
    constants = _dict(said, "constants")
    peripherals = tuple(_peripheral(name, base, said, constants) for name, base in list(said["csr_bases"].items())[:_MOST] if _is_address(base))
    return Soc(
        _processor(constants),
        constants["config_clock_frequency"] if _is_address(constants.get("config_clock_frequency")) else 0,
        tuple(sorted(_memories(_dict(said, "memories")), key=lambda memory: memory.base)),
        tuple(sorted(peripherals, key=lambda each: each.base)),
    )


def size_text(size: int) -> str:
    unit = next(((amount, name) for amount, name in _UNITS if size >= amount and size % amount == 0), None)
    return f"{size // unit[0]} {unit[1]}" if unit else f"{size} bytes"


def soc_text(soc: Soc) -> str:
    """For an agent, or who writes the program: each address with what is there."""
    mhz = f" at {soc.frequency / 1e6:g} MHz" if soc.frequency else ""
    lines = [f"Processor: {soc.processor or 'none'}{mhz}", "", "Memories:"]
    lines += [f"  {memory.base:#010x}  {size_text(memory.size):>10}  {memory.name}{'' if memory.cached else '  (not cached)'}" for memory in soc.memories]
    for each in soc.peripherals:
        interrupt = f", interrupt {each.interrupt}" if each.interrupt is not None else ""
        lines += ["", f"{each.name}: {each.made_by or 'a peripheral'} at {each.base:#010x}{interrupt}"]
        lines += [f"  {register.address:#010x}  {'read only ' if register.read_only else 'read write'}  {register.name}" for register in each.registers]
    return "\n".join(lines)


def _processor(constants: dict) -> str:
    kind, variant = (str(constants.get(f"config_cpu_{what}") or "") for what in ("type", "variant"))
    return "" if kind in ("", "None") else " ".join(filter(None, [kind.lower(), variant.lower()]))


def _memories(said: dict) -> list[Memory]:
    whole = [(name, each) for name, each in list(said.items())[:_MOST] if isinstance(each, dict) and _is_address(each.get("base")) and _is_address(each.get("size"))]
    return [Memory(name, each["base"], each["size"], "cached" in str(each.get("type", "")).split("+")) for name, each in whole]


def _peripheral(name: str, base: int, said: dict, constants: dict) -> Peripheral:
    made_by = _dict(said, "cores").get(name)
    interrupt = constants.get(f"{name.lower()}_interrupt")
    return Peripheral(
        name, made_by if isinstance(made_by, str) else "", base, _registers(name, said),
        interrupt if _is_address(interrupt) else None,
    )


def _registers(peripheral: str, said: dict) -> tuple[Register, ...]:
    """Its own: `uart_phy_...` is of `uart_phy` when there is one, not of `uart`."""
    longer = [f"{other}_" for other in said["csr_bases"] if other.startswith(f"{peripheral}_")]
    found = []
    for name, each in list(_dict(said, "csr_registers").items())[:_MOST]:
        own = name.startswith(f"{peripheral}_") and not any(name.startswith(other) for other in longer)
        if own and isinstance(each, dict) and _is_address(each.get("addr")):
            words = each.get("size")
            found.append(Register(name.removeprefix(f"{peripheral}_"), each["addr"], words if _is_address(words) else 1, each.get("type") == "ro"))
    return tuple(sorted(found, key=lambda register: register.address))


def _dict(said: dict, key: str) -> dict:
    value = said.get(key)
    return value if isinstance(value, dict) else {}


def _is_address(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
