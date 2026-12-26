import pytest

from candide.dap.arm_fault import fault_text


@pytest.mark.parametrize(("registers", "said"), [
    ((0x8200, 1 << 30, 0, 0x50000000), "Fault: it read or wrote where there is nothing, at 0x50000000"),
    ((0x0082, 1 << 30, 0x20000010, 0), "Fault: it read or wrote memory that is protected, at 0x20000010"),
    ((0x0200, 1 << 30, 0x1234, 0x5678), "Fault: it read or wrote where there is nothing"),  # no address is known: those are of before
    ((1 << 25, 1 << 30, 0, 0), "Fault: it divided by zero"),
    ((1 << 10 | 1 << 12, 0, 0, 0), "Fault: a write a few instructions before this one went where there is nothing; there was no room on the stack for an interrupt"),
    ((0, 2, 0, 0), "Fault: the table of interrupts cannot be read"),
    ((0, 0, 0, 0), "Fault: the processor does not say why"),  # a Cortex-M0 has none of these registers
])
def test_the_registers_in_words(registers, said):
    assert fault_text(*registers) == said
