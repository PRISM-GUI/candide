"""A program that goes wrong on an emulated Cortex-M4: what the real debugger and the real tools say of it. Where QEMU and an ARM compiler are."""

import pathlib
import shutil
import subprocess
import time

import pytest

from candide.core.board_addresses import BoardAddresses, code_places
from candide.core.breakpoints import Breakpoints
from candide.dap.session import DebugSession
from candide.plugins import mcu_debug

_QEMU, _GCC = shutil.which("qemu-system-arm"), shutil.which("arm-none-eabi-gcc")
pytestmark = pytest.mark.skipif(not (_QEMU and _GCC), reason="needs qemu-system-arm and arm-none-eabi-gcc")

START = """extern int main(void);
extern unsigned _stack;
void HardFault_Handler(void) { for (;;) {} }
void Reset_Handler(void) { main(); for (;;) {} }
__attribute__((section(".isr"), used)) const void *vectors[16] = {
    &_stack, Reset_Handler, HardFault_Handler, HardFault_Handler, HardFault_Handler, HardFault_Handler, HardFault_Handler};
"""
MAIN = """volatile int total;
__attribute__((noinline)) void store(volatile unsigned *where, int what) {
    *where = what;
}
__attribute__((noinline)) int divide(int a, int b) {
    *(volatile unsigned *)0xE000ED14 |= 1u << 4;
    return a / b;
}
int main(void) {
    if (KIND == 1) store((unsigned *)0x50000000, 3);
    if (KIND == 2) total = divide(10, total);
    return 0;
}
"""
LINK = """ENTRY(Reset_Handler)
MEMORY { FLASH (rx) : ORIGIN = 0, LENGTH = 1M  RAM (rwx) : ORIGIN = 0x20000000, LENGTH = 128K }
_stack = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS { .text : { KEEP(*(.isr)) *(.text*) *(.rodata*) } > FLASH  .bss : { *(.data*) *(.bss*) *(COMMON) } > RAM }
"""


def _built(folder: pathlib.Path, kind: int) -> pathlib.Path:
    for name, text in (("start.c", START), ("main.c", MAIN), ("link.ld", LINK)):
        (folder / name).write_text(text, encoding="utf-8")
    flags = ["-mcpu=cortex-m4", "-mthumb", "-g", "-O1", f"-DKIND={kind}", "-nostdlib", "-ffreestanding", "-T", "link.ld"]
    subprocess.run([_GCC, *flags, "start.c", "main.c", "-o", "app.elf"], cwd=folder, check=True, capture_output=True)
    return folder / "app.elf"


@pytest.mark.parametrize(("kind", "said", "calls"), [
    (1, "Paused at main.c:3: Fault: it read or wrote where there is nothing, at 0x50000000", ["store", "main"]),
    (2, "Paused at main.c:7: Fault: it divided by zero", ["divide", "main"]),
])
def test_a_fault_is_shown_where_the_program_was_with_why(tmp_path, kind, said, calls):
    if (gdb := mcu_debug.arm_gdb()) is None:
        pytest.skip("no gdb here knows ARM")
    program, states = _built(tmp_path, kind), []
    serve = [_QEMU, "-M", "mps2-an386", "-nographic", "-monitor", "none", "-serial", "none", "-S", "-gdb", "stdio", "-kernel", str(program)]
    adapter = mcu_debug.adapter(gdb)
    breakpoints = Breakpoints()
    breakpoints.toggle("start.c", 2)  # as OpenOCD stops there by itself
    session = DebugSession(
        adapter.command, tmp_path, None, mcu_debug.launch(program, serve), breakpoints, tmp_path, states.append, lambda _lines: None, reads_only=True, helper="gdb"
    )
    try:
        session.start()
        _wait(lambda: states and states[-1].status in ("paused", "ended"))
        assert states[-1].exception == ""
        session.resume()
        _wait(lambda: states[-1].exception)
        assert states[-1].text == said
        assert [frame.name for frame in states[-1].frames][2:4] == calls and states[-1].shown.name == calls[0]
    finally:
        session.stop()


def _wait(condition):
    end = time.monotonic() + 30
    while not condition():
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.02)


def test_the_addresses_of_a_crash_have_their_lines(tmp_path):
    program = _built(tmp_path, 1)
    named = subprocess.run(["arm-none-eabi-nm", str(program)], capture_output=True, text=True, check=True).stdout.splitlines()
    store = next(int(line.split()[0], 16) for line in named if line.endswith(" store"))
    explained = BoardAddresses(tmp_path, lambda: (program, [_GCC]))
    assert explained([f"PC: {store:#010x} SP: 0x20001000", "ready"]) == [f"PC: {store:#010x} SP: 0x20001000", f"  {store:#010x}  store  main.c:3", "ready"]
    assert len(code_places(program)) == 1
