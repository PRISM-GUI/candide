"""A system on a chip drawn as cards: the processor, what it reads and writes by its address, and the registers. Pure."""

from __future__ import annotations

from candide.core.soc import Memory, Peripheral, Register, Soc, size_text
from candide.plugins.hdl_netlist import Module
from candide.ui.blocks_drawing import Card, Drawing, cut

PROCESSOR, REGISTERS = "processor", "registers"  # families, as "memory" and "module"
_REGISTERS_OF_LITEX = "csr"  # the memory where they all are


def soc_drawing(soc: Soc, top: Module, words: str = "") -> tuple[Drawing, dict[int, str]]:
    """And the box of the top module that a card is, by the card's number. `words`: only what has them in a name."""
    wanted = words.casefold()
    peripherals = [each for each in soc.peripherals if _has(wanted, each.name, each.made_by, *(register.name for register in each.registers))]
    memories = [memory for memory in soc.memories if memory.name != _REGISTERS_OF_LITEX and _has(wanted, memory.name)]
    cards = [_processor(soc), *map(_memory, memories)]
    links = [(0, number, f"{memory.base:#010x}") for number, memory in enumerate(memories, 1)]
    if peripherals:
        bus = len(cards)
        cards += [Card("registers", "of the peripherals", REGISTERS, (), ""), *map(_peripheral, peripherals)]
        links += [(0, bus, ""), *((bus, bus + number, f"{each.base:#010x}") for number, each in enumerate(peripherals, 1))]
    there = {box.name for box in top.boxes}
    boxes = {number: card.title for number, card in enumerate(cards) if card.title in there}
    note = "" if peripherals or memories or not words else f"nothing here is named {words}"
    return Drawing((), tuple(cards), tuple(links), (), note), boxes


def _has(wanted: str, *names: str) -> bool:
    return any(wanted in name.casefold() for name in names)


def _processor(soc: Soc) -> Card:
    return Card(soc.processor or "bus", f"{soc.frequency / 1e6:g} MHz" if soc.frequency else "", PROCESSOR, (), "")


def _memory(memory: Memory) -> Card:
    last = memory.base + max(memory.size, 1) - 1
    return Card(memory.name, size_text(memory.size), "memory", () if memory.cached else ("not cached",), f"{memory.base:#010x} to {last:#010x}")


def _peripheral(each: Peripheral) -> Card:
    interrupt = [f"interrupt {each.interrupt}"] if each.interrupt is not None else []
    tooltip = "\n".join(f"{register.address:#010x} {_register(register)}" for register in each.registers)
    return Card(each.name, each.made_by, "module", (*interrupt, *cut([_register(register) for register in each.registers])), tooltip)


def _register(register: Register) -> str:
    return f"{'r ' if register.read_only else 'rw'} {register.name}"
