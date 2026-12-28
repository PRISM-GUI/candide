"""What a program of a Keil µVision project starts with, for GCC: its file in the language of ARM's assembler, which GCC does not read, said again;
and the script of the linker, which µVision makes by itself. Pure."""

from __future__ import annotations

import itertools
import re
from collections.abc import Iterator
from dataclasses import dataclass

_WORD = r"[A-Za-z_]\w*"
_NAME = re.compile(_WORD, re.ASCII)
_AREA = re.compile(r"^\s+AREA\b", re.MULTILINE)
_TABLE = re.compile(rf"^(?P<label>{_WORD})?\s*DCD\s+(?P<said>[^;]+)", re.ASCII)
_SIZE = re.compile(r"^(?P<which>Stack|Heap)_Size\s+EQU\s+(?P<size>0x[0-9A-Fa-f]{1,8}|\d{1,10})\b", re.MULTILINE | re.ASCII)
_RESET = re.compile(r"^Reset_Handler\s+PROC\b(?P<said>.*?)^\s+ENDP\b", re.MULTILINE | re.DOTALL)
_USUAL = re.compile(r"(?:EXPORT|IMPORT|EXTERN)\b.*|LDR R0, ?= ?(?:SystemInit|__main)|B(?:L|X|LX) R0|BLX? (?:SystemInit|__main)|B __main", re.IGNORECASE)
_A_NUMBER = re.compile(r"0x[0-9A-Fa-f]{1,8}|\d{1,10}")
_MOST_ENTRIES = 1_000  # a Cortex-M has 496 at most


@dataclass(frozen=True)
class Memory:
    start: int
    size: int


@dataclass(frozen=True)
class Startup:
    """What a startup file says: what its table of interrupts holds, without the stack it begins with; and how much it keeps for the stack and
    the heap."""

    table: tuple[str, ...]
    stack: int = 0x400
    heap: int = 0x200
    system_init: bool = True
    more: tuple[str, ...] = ()  # what its Reset_Handler does beside SystemInit and main, which the one for GCC does not


def is_for_armasm(text: str) -> bool:
    return _AREA.search(text) is not None


def read_startup(text: str) -> Startup | None:
    """None for another file of ARM's assembler, which holds no table."""
    table = tuple(itertools.islice(_entries(text), _MOST_ENTRIES))
    if len(table) < 2 or table[1] != "Reset_Handler":
        return None
    sizes = {found["which"]: min(int(found["size"], 16 if found["size"].startswith("0x") else 10), 1 << 24) for found in _SIZE.finditer(text)}
    return Startup(
        table[1:], sizes.get("Stack") or Startup.stack, sizes.get("Heap", Startup.heap), re.search(r"\bSystemInit\b", text) is not None, _more(text)
    )


def _more(text: str) -> tuple[str, ...]:
    found = _RESET.search(text)
    lines = (" ".join(line.split(";")[0].split()) for line in found["said"].splitlines()) if found else ()
    return tuple(line for line in lines if line and not _USUAL.fullmatch(line))


def _entries(text: str) -> Iterator[str]:
    """The words of the table at __Vectors, up to its end."""
    inside = False
    for line in text.splitlines():
        found = _TABLE.match(line)
        inside = inside or (found is not None and found["label"] == "__Vectors") or line.split(";")[0].strip() == "__Vectors"
        if not inside:
            continue
        if line.startswith("__Vectors_End"):
            return
        for word in found["said"].split(",") if found else ():
            yield word.strip()


def startup_file(startup: Startup) -> str:
    """For GCC's assembler, as the makers of chips write theirs."""
    handlers = list(dict.fromkeys(word for word in startup.table if _NAME.fullmatch(word) and word != "Reset_Handler"))
    weak = "".join(f"  .weak {name}\n  .thumb_set {name}, Default_Handler\n" for name in handlers)
    table = "".join(f"  .word {word if _NAME.fullmatch(word) or _A_NUMBER.fullmatch(word) else 0}\n" for word in startup.table)
    call = "  bl SystemInit\n" if startup.system_init else ""
    return _STARTUP.replace("@CALL@", call).replace("@TABLE@", table).replace("@WEAK@", weak)


def linker_script(rom: Memory, ram: Memory, startup: Startup) -> str:
    said = {"ROM": f"{rom.start:#010x}, LENGTH = {rom.size:#x}", "RAM": f"{ram.start:#010x}, LENGTH = {ram.size:#x}", "HEAP": f"{startup.heap:#x}", "STACK": f"{startup.stack:#x}"}
    script = _SCRIPT
    for name, value in said.items():
        script = script.replace(f"@{name}@", value)
    return script


_STARTUP = """/* Written by Candide from the startup file of the Keil project, which is for ARM's own assembler. */
  .syntax unified
  .thumb

  .section .text.Reset_Handler
  .weak Reset_Handler
  .type Reset_Handler, %function
Reset_Handler:
  ldr r0, =_estack
  mov sp, r0
@CALL@  ldr r0, =_sdata
  ldr r1, =_edata
  ldr r2, =_sidata
  b 2f
1:
  ldr r3, [r2]
  str r3, [r0]
  adds r2, r2, #4
  adds r0, r0, #4
2:
  cmp r0, r1
  bcc 1b
  ldr r0, =_sbss
  ldr r1, =_ebss
  movs r3, #0
  b 4f
3:
  str r3, [r0]
  adds r0, r0, #4
4:
  cmp r0, r1
  bcc 3b
  bl __libc_init_array
  bl main
5:
  b 5b
  .size Reset_Handler, .-Reset_Handler

  .section .text.Default_Handler, "ax", %progbits
  .type Default_Handler, %function
Default_Handler:
  b Default_Handler
  .size Default_Handler, .-Default_Handler

  .section .isr_vector, "a", %progbits
  .global __Vectors
  .type __Vectors, %object
__Vectors:
  .word _estack
@TABLE@  .size __Vectors, .-__Vectors

@WEAK@"""

_SCRIPT = """/* Written by Candide from the memories the Keil project names. */
ENTRY(Reset_Handler)

MEMORY
{
  FLASH (rx) : ORIGIN = @ROM@
  RAM (xrw) : ORIGIN = @RAM@
}

_estack = (ORIGIN(RAM) + LENGTH(RAM)) & ~7;
_Min_Heap_Size = @HEAP@;
_Min_Stack_Size = @STACK@;

SECTIONS
{
  .isr_vector :
  {
    . = ALIGN(4);
    KEEP(*(.isr_vector))
    . = ALIGN(4);
  } > FLASH

  .text :
  {
    . = ALIGN(4);
    *(.text)
    *(.text*)
    *(.glue_7)
    *(.glue_7t)
    *(.eh_frame)
    KEEP(*(.init))
    KEEP(*(.fini))
    . = ALIGN(4);
    _etext = .;
  } > FLASH

  .rodata :
  {
    . = ALIGN(4);
    *(.rodata)
    *(.rodata*)
    . = ALIGN(4);
  } > FLASH

  .ARM.extab : { *(.ARM.extab* .gnu.linkonce.armextab.*) } > FLASH
  .ARM.exidx :
  {
    __exidx_start = .;
    *(.ARM.exidx*)
    __exidx_end = .;
  } > FLASH

  .preinit_array :
  {
    PROVIDE_HIDDEN(__preinit_array_start = .);
    KEEP(*(.preinit_array*))
    PROVIDE_HIDDEN(__preinit_array_end = .);
  } > FLASH

  .init_array :
  {
    PROVIDE_HIDDEN(__init_array_start = .);
    KEEP(*(SORT(.init_array.*)))
    KEEP(*(.init_array*))
    PROVIDE_HIDDEN(__init_array_end = .);
  } > FLASH

  .fini_array :
  {
    PROVIDE_HIDDEN(__fini_array_start = .);
    KEEP(*(SORT(.fini_array.*)))
    KEEP(*(.fini_array*))
    PROVIDE_HIDDEN(__fini_array_end = .);
  } > FLASH

  _sidata = LOADADDR(.data);
  .data :
  {
    . = ALIGN(4);
    _sdata = .;
    *(.data)
    *(.data*)
    *(.RamFunc)
    *(.RamFunc*)
    . = ALIGN(4);
    _edata = .;
  } > RAM AT > FLASH

  .bss (NOLOAD) :
  {
    . = ALIGN(4);
    _sbss = .;
    __bss_start__ = _sbss;
    *(.bss)
    *(.bss*)
    *(COMMON)
    . = ALIGN(4);
    _ebss = .;
    __bss_end__ = _ebss;
  } > RAM

  ._user_heap_stack (NOLOAD) :
  {
    . = ALIGN(8);
    PROVIDE(end = .);
    PROVIDE(_end = .);
    . = . + _Min_Heap_Size;
    . = . + _Min_Stack_Size;
    . = ALIGN(8);
  } > RAM

  .ARM.attributes 0 : { *(.ARM.attributes) }
}
"""
