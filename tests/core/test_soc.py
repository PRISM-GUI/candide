import json

import pytest

from candide.core.soc import Memory, read_soc, size_text, soc_text

SAID = {
    "csr_bases": {"uart": 0xF0001000, "ctrl": 0xF0000000, "uart_phy": 0xF0002000},
    "csr_registers": {
        "ctrl_reset": {"addr": 0xF0000000, "size": 1, "type": "rw"},
        "uart_txfull": {"addr": 0xF0001004, "size": 1, "type": "ro"},
        "uart_rxtx": {"addr": 0xF0001000, "size": 1, "type": "rw"},
        "uart_phy_tuning_word": {"addr": 0xF0002000, "size": 1, "type": "rw"},
    },
    "constants": {"config_clock_frequency": 27000000, "config_cpu_type": "VEXRISCV", "config_cpu_variant": "minimal", "uart_interrupt": 0},
    "memories": {
        "sram": {"base": 0x10000000, "size": 8192, "type": "cached"},
        "rom": {"base": 0, "size": 65536, "type": "cached"},
        "csr": {"base": 0xF0000000, "size": 65536, "type": "io"},
    },
    "cores": {"uart": "UART", "ctrl": "SoCController"},
}


def test_a_soc_is_read_in_the_order_of_its_addresses():
    soc = read_soc(json.dumps(SAID))
    assert (soc.processor, soc.frequency) == ("vexriscv minimal", 27_000_000)
    assert [memory.name for memory in soc.memories] == ["rom", "sram", "csr"]
    assert soc.memories[1] == Memory("sram", 0x10000000, 8192, True)
    ctrl, uart, phy = soc.peripherals
    assert (ctrl.name, ctrl.made_by, ctrl.interrupt) == ("ctrl", "SoCController", None)
    assert [(register.name, register.read_only) for register in uart.registers] == [("rxtx", False), ("txfull", True)]
    assert (uart.interrupt, phy.made_by, [register.name for register in phy.registers]) == (0, "", ["tuning_word"])


def test_it_is_said_as_text():
    text = soc_text(read_soc(json.dumps(SAID)))
    assert "Processor: vexriscv minimal at 27 MHz" in text
    assert "  0x10000000        8 KB  sram" in text
    assert "0xf0000000       64 KB  csr  (not cached)" in text
    assert "uart: UART at 0xf0001000, interrupt 0" in text and "  0xf0001004  read only   txfull" in text


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"csr_bases": 3}'])
def test_another_file_is_refused(text):
    with pytest.raises(ValueError):
        read_soc(text)


def test_what_is_strange_in_it_is_left_out():
    soc = read_soc(json.dumps({"csr_bases": {"a": "x", "b": 4}, "memories": {"m": 1, "n": {"base": -1, "size": 2}}, "csr_registers": [], "cores": {"b": 7}}))
    assert ([each.name for each in soc.peripherals], soc.memories, soc.processor) == (["b"], (), "")


def test_a_size_is_said_in_its_unit():
    assert [size_text(size) for size in (512, 65536, 3 << 20, 1 << 30, 1025)] == ["512 bytes", "64 KB", "3 MB", "1 GB", "1025 bytes"]
