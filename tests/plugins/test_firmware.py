"""Programs of microcontrollers: where they go, how full they make the chip."""

import struct

import pytest

from candide.plugins.firmware import (
    FirmwareError, Memory, check_goes_in, esp_partition, esp_ram, esp_usage, flash_image, linked_memories, segments, usage,
)

FLASH, RAM = Memory(0x08000000, 512 * 1024), Memory(0x20000000, 128 * 1024)


def elf(*parts, machine=40):
    """An ELF of (address, address in the flash, data, size in memory) segments."""
    at = 52 + 32 * len(parts)
    header = struct.pack("<4sBBBB8xHHIIIIIHHHHHH", b"\x7fELF", 1, 1, 1, 0, 2, machine, 1, 0, 52, 0, 0, 52, 32, len(parts), 40, 0, 0)
    table, body = b"", b""
    for address, kept, data, size in parts:
        table += struct.pack("<8I", 1, at + len(body), address, kept, len(data), size, 5, 4)
        body += data
    return header + table + body


BLINK = elf((0x08000000, 0x08000000, b"code", 4), (0x20000000, 0x08000008, b"var", 13))


def test_the_usage_counts_the_flash_and_the_ram():
    assert usage(segments(BLINK), Memory(0x08000000, 100), Memory(0x20000000, 100)) == "7.0 % of the flash used, 13.0 % of the RAM"


MAP = """Archive member included to satisfy reference by file (symbol)

Memory Configuration

Name             Origin             Length             Attributes
DTCMRAM          0x20000000         0x00000064         xrw
RAM              0x24000000         0x00080000         xrw
SPARE            0x30000000         0x00000000         xrw
FLASH            0x0000000090000000 0x00000000000000c8 xr
*default*        0x00000000         0xffffffff

Linker script and memory map

FAKE             0x00000000         0x00000001
"""


def test_the_usage_is_of_the_memories_the_linker_was_given():
    """As a program of an STM32H750 in the flash beside the chip, whose variables are in its fast RAM: "0.0 % of the flash used"."""
    outside = segments(elf((0x90000000, 0x90000000, b"code", 4), (0x20000000, 0x90000008, b"var", 13)))
    linked = linked_memories(MAP)
    assert linked == {"DTCMRAM": Memory(0x20000000, 100), "RAM": Memory(0x24000000, 0x80000), "FLASH": Memory(0x90000000, 200)}
    assert usage(outside, FLASH, RAM, linked) == "3.5 % of the flash used, 13.0 % of DTCMRAM"
    assert usage(segments(BLINK), Memory(0x08000000, 100), Memory(0x20000000, 100), linked) == "7.0 % of the flash used, 13.0 % of the RAM"  # not its map
    assert linked_memories("") == linked_memories("Memory Configuration") == {}


def test_a_memory_that_holds_little_of_the_whole_is_not_said():
    """As the Pico's two for the stacks."""
    found = segments(elf((0x10000000, 0x10000000, b"code", 4), (0x20000000, 0x20000000, b"", 80), (0x20040000, 0x20040000, b"", 20)))
    linked = {"FLASH": Memory(0x10000000, 100), "RAM": Memory(0x20000000, 800), "SCRATCH_X": Memory(0x20040000, 40)}
    assert usage(found, FLASH, RAM, linked) == "4.0 % of the flash used, 10.0 % of the RAM"


def test_the_flash_image_has_each_part_at_its_place():
    assert flash_image(segments(BLINK), FLASH) == b"code\xff\xff\xff\xffvar"


def test_memory_that_is_only_cleared_needs_no_flash():
    found = segments(elf((0x08000000, 0x08000000, b"code", 4), (0xC0000000, 0xC0000000, b"", 1 << 23)))
    check_goes_in(found, FLASH)
    assert flash_image(found, FLASH) == b"code"


@pytest.mark.parametrize(
    ("program", "why"),
    [
        (b"", "cut short"),
        (BLINK[:60], "cut short"),
        (b"\x7fELF" + b"\2" * 100, "not a program for an ARM"),
        (elf((0, 0, b"code", 4), machine=62), "not a program for an ARM"),
    ],
)
def test_what_is_no_program_for_the_chip_is_refused(program, why):
    with pytest.raises(FirmwareError, match=why):
        segments(program)


@pytest.mark.parametrize("found", [[], segments(elf((0x90000000, 0x90000000, b"code", 4))), segments(elf((0x0807FFFE, 0x0807FFFE, b"code", 4)))])
def test_nothing_is_written_when_part_of_it_goes_elsewhere(found):
    with pytest.raises(FirmwareError):
        flash_image(found, FLASH)


def _partition(kind, size, label):
    return struct.pack("<HBBII16sI", 0x50AA, kind, 0, 0x10000, size, label, 0)


def test_the_place_of_a_program_is_the_smallest_of_its_partitions():
    table = _partition(1, 0x6000, b"nvs") + _partition(0, 0x200000, b"ota_0") + _partition(0, 0x100000, b"ota_1") + b"\xeb\xeb" + b"\xff" * 30
    assert esp_partition(table) == 0x100000
    assert esp_partition(table + b"\xff" * 7) == 0x100000
    assert esp_partition(b"") == esp_partition(b"\xff" * 64) == 0


def test_the_ram_of_an_esp32_is_the_one_variables_go_to():
    said = '{"layout": [{"name": "IRAM", "total": 10, "used": 9}, {"name": "%s", "total": 200, "used": 50}]}'
    assert esp_ram(said % "DRAM") == esp_ram(said % "DIRAM") == 0.25
    assert esp_ram("a warning") is esp_ram('{"layout": []}') is esp_ram("[]") is None


def test_what_is_not_known_is_not_said():
    assert esp_usage(100, 1000, 0.25) == "10.0 % of its place in the flash used, 25.0 % of the RAM"
    assert esp_usage(100, 0, 0.25) == "25.0 % of the RAM" and esp_usage(0, 0, None) == ""


def test_what_begins_where_a_memory_ends_is_not_in_it():
    """As the disk image that DeskHop keeps after its program: "134.0 % of the flash used"."""
    found = segments(elf((0x10000000, 0x10000000, b"code" * 25, 100), (0x10000064, 0x10000064, b"disk" * 10, 40)))
    linked = {"FLASH": Memory(0x10000000, 100), "DISK_IMAGE": Memory(0x10000064, 80)}
    assert usage(found, FLASH, RAM, linked) == "100.0 % of the flash used, 50.0 % of DISK_IMAGE used"
    assert not Memory(0, 10).holds(10) and Memory(0, 10).holds(9) and Memory(0, 10).holds(0, 10)
