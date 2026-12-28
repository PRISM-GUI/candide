"""A startup file for ARM's assembler said again for GCC, and the script of the linker. Real ones are built by hand on Keil projects of GitHub."""

import pytest


from candide.plugins.keil_startup import Memory, Startup, linker_script, read_startup, startup_file
from plugins.keil_help import STARTUP


def test_what_a_startup_says():
    assert read_startup(STARTUP) == Startup(("Reset_Handler", "NMI_Handler"), 0x400, 0x200, True)
    assert read_startup("  AREA x\nthing PROC\n ENDP\n") is None


@pytest.mark.parametrize(("stack", "heap", "sizes"), [
    ("0x800", "0", (0x800, 0)), ("0", "00000000", (0x400, 0)), ("010", "0x0", (10, 0)), ("9" * 5000, "0x" + "F" * 5000, (0x400, 0x200)),
])  # fmt: skip
def test_the_sizes_of_the_stack_and_the_heap(stack, heap, sizes):
    said = read_startup(STARTUP.replace("0x400", stack).replace("0x200", heap))
    assert (said.stack, said.heap) == sizes


def test_a_table_is_read_as_makers_write_it():
    text = STARTUP.replace("__Vectors       DCD     __initial_sp\n", "__Vectors\n                DCD     __initial_sp ; the stack\n")
    text = text.replace("DCD     NMI_Handler", "DCD     0, 0xFFFFFFFF, NMI_Handler + 0, UART_IRQHandler")
    said = read_startup(text)
    assert said.table == ("Reset_Handler", "0", "0xFFFFFFFF", "NMI_Handler + 0", "UART_IRQHandler")
    assert "  .word _estack\n  .word Reset_Handler\n  .word 0\n  .word 0xFFFFFFFF\n  .word 0\n  .word UART_IRQHandler\n" in startup_file(said)


def test_a_table_without_end_is_cut():
    assert len(read_startup(STARTUP.replace("DCD     NMI_Handler", "DCD     " + "0," * 300_000 + "0")).table) == 999


def test_what_a_reset_does_beside_the_usual():
    assert read_startup(STARTUP).more == ()
    unusual = STARTUP.replace("                BLX     R0\n", "                BLX     R0        \n                LDR     R0, =0x40021018 ; clocks\n                BL      BoardInit\n")
    assert read_startup(unusual).more == ("LDR R0, =0x40021018", "BL BoardInit")


def test_the_stack_begins_on_eight_bytes():
    script = linker_script(Memory(0x08000000, 0x10000), Memory(0x20000000, 0x5001), Startup(()))
    assert "_estack = (ORIGIN(RAM) + LENGTH(RAM)) & ~7;" in script and "RAM (xrw) : ORIGIN = 0x20000000, LENGTH = 0x5001" in script
