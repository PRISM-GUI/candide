"""Why an Arm Cortex-M stopped working, as its fault registers tell. Pure.

https://developer.arm.com/documentation/100235/latest (Cortex-M33 Devices Generic User Guide, System Control Block)"""

from __future__ import annotations

REGISTERS = (0xE000ED28, 0xE000ED2C, 0xE000ED34, 0xE000ED38)  # CFSR, HFSR, MMFAR, BFAR: reading them changes nothing
HANDLERS = range(3, 8)  # the exceptions of a fault, HardFault to SecureFault
_MEMORY_ADDRESS, _BUS_ADDRESS = 1 << 7, 1 << 15  # of CFSR: the address is known
_WHY = {
    1 << 9: "it read or wrote where there is nothing",
    1 << 1: "it read or wrote memory that is protected",
    1 << 25: "it divided by zero",
    1 << 24: "it used an address that is not a multiple of the value's size",
    1 << 8: "it jumped where there is no code",
    1 << 0: "it jumped into memory that is protected, or that holds no code",
    1 << 17: "it jumped to an address that is not a function's",
    1 << 16: "it ran something that is no instruction: maybe memory that was written over",
    1 << 19: "it used the floating point unit, which is off or not there",
    1 << 20: "its stack is full",
    1 << 18: "an interrupt returned with a wrong address: the stack was written over",
    1 << 10: "a write a few instructions before this one went where there is nothing",
    1 << 12: "there was no room on the stack for an interrupt",
    1 << 4: "there was no room on the stack for an interrupt",
    1 << 13: "there was no room on the stack for the floating point registers",
    1 << 5: "there was no room on the stack for the floating point registers",
    1 << 11: "the stack was written over: an interrupt could not return",
    1 << 3: "the stack was written over: an interrupt could not return",
}
_NO_VECTOR = 1 << 1  # of HFSR


def fault_text(cause: int, hard: int, memory_address: int, bus_address: int) -> str:
    """From the four registers, in the order of REGISTERS."""
    known = (memory_address if cause & _MEMORY_ADDRESS else None, bus_address if cause & _BUS_ADDRESS else None)
    where = next((f", at {address:#010x}" for address in known if address is not None), "")
    why = list(dict.fromkeys(words for bit, words in _WHY.items() if cause & bit))
    if hard & _NO_VECTOR:
        why.append("the table of interrupts cannot be read")
    return f"Fault: {'; '.join(why)}{where}" if why else "Fault: the processor does not say why"
