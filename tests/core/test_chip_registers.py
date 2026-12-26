import pytest

from candide.core import chip_registers
from candide.core.chip_registers import RegistersError, file_for, read_chip


def _read(peripherals, device=""):
    return read_chip(f"<device>{device}<peripherals>{peripherals}</peripherals></device>".encode())


def _register(name, more="", offset="0", tag="register"):
    return f"<{tag}><name>{name}</name><addressOffset>{offset}</addressOffset>{more}</{tag}>"


def _peripheral(registers, name="A", base="0x1000", more=""):
    return f"<peripheral><name>{name}</name><baseAddress>{base}</baseAddress>{more}<registers>{registers}</registers></peripheral>"


def _places(peripheral):
    return [(register.name, register.address, register.size) for register in peripheral.registers()]


@pytest.mark.parametrize("chip, wanted", [
    ("STM32F746NG", "svd/STM32F7x6.svd"), ("STM32F411CE", "STM32F411.svd"), ("STM32H7B3LI", "STM32H7B3x.svd"), ("RP2040", "RP2040.svd"),
    ("esp32c3", "esp32c3.svd"), ("esp32", "esp32.svd"), ("esp32c6", ""), ("STM32G474RE", ""),
])
def test_the_file_of_a_chip_is_known_by_its_name(chip, wanted):
    files = ["STM32F411.svd", "STM32F4x1.svd", "svd/STM32F7x6.svd", "STM32H7B3x.svd", "RP2040.svd", "esp32.svd", "esp32c3.svd", "STM32G474RE.txt", "ARMCM7.svd"]
    assert file_for(chip, files) == wanted


def test_a_peripheral_may_be_as_another():
    first, second = _read(
        _peripheral(_register("CR") + _register("SR", "<size>16</size>", "4"), more="<description>One</description><size>8</size>")
        + '<peripheral derivedFrom="A"><name>B</name><baseAddress>0x2000</baseAddress></peripheral>'
    ).peripherals
    assert _places(first) == [("CR", 0x1000, 1), ("SR", 0x1004, 2)]
    assert _places(second) == [("CR", 0x2000, 1), ("SR", 0x2004, 2)] and second.text == "One"


def test_arrays_and_groups_of_registers_have_each_of_theirs():
    many = "<dim>3</dim><dimIncrement>4</dimIncrement>"
    held = _register("CH%s", "<dim>2</dim><dimIncrement>0x10</dimIncrement><dimIndex>A,B</dimIndex>" + _register("CNT", offset="8"), "0x100", "cluster")
    (one,) = _read(_peripheral(_register("D[%s]", many) + _register("E%s", many + "<dimIndex>4-6</dimIndex>", "0x20") + held)).peripherals
    assert [(name, address - 0x1000) for name, address, _size in _places(one)] == [
        ("D[0]", 0), ("D[1]", 4), ("D[2]", 8), ("E4", 0x20), ("E5", 0x24), ("E6", 0x28), ("CHA.CNT", 0x108), ("CHB.CNT", 0x118),
    ]


def test_a_register_may_be_as_another():
    field = "<fields><field><name>ON</name><lsb>3</lsb><msb>4</msb></field></fields>"
    like = '<register derivedFrom="ONE"><name>TWO</name><addressOffset>4</addressOffset></register>'
    (one,) = _read(_peripheral(_register("ONE", field + "<readAction>clear</readAction>") + like)).peripherals
    two = one.registers()[1]
    assert [(field.name, field.said(0b10111)) for field in two.fields] == [("ON", "2")]
    assert two.unread


def test_what_a_file_unfolds_into_is_bounded(monkeypatch):
    many = "<dim>999999999</dim><dimIncrement>1</dimIncrement>"
    deep = _register("X")
    for _ in range(20):
        deep = _register("C%s", many + deep, tag="cluster")
    (one,) = _read(_peripheral(_register("D%s", many + "<dimIndex>0-99999999999</dimIndex>") + deep)).peripherals
    assert len(one.registers()) == chip_registers._MOST_REGISTERS


@pytest.mark.parametrize("more", [
    "<size>7777777</size>", "<size>-3</size>", "<fields><field><name>F</name><bitRange>[999:0]</bitRange></field></fields>",
    "<fields><field><name>F</name><bitOffset>99999999999</bitOffset><bitWidth>0</bitWidth></field><junk/></fields>", "<dim>x</dim>",
])
def test_numbers_that_make_no_sense_do_no_harm(more):
    (register,) = _read(_peripheral(_register("R", more), base="0xFFFFFFFFFFFFFFFFFFFF")).peripherals[0].registers()
    assert register.size == 4 and all(field.said(2**32 - 1) for field in register.fields)


def test_the_text_of_a_file_is_one_short_line():
    (one,) = _read(_peripheral("", more=f"<description>a\n\t b\u202e{'c' * 500}</description>")).peripherals
    assert one.text.startswith("a bccc") and len(one.text) == 90


def test_a_deep_or_empty_file_is_refused():
    for data in (b"", b"<device/>", b"\xff\xfe\x00", b"<device><peripherals/></device>"):
        with pytest.raises(RegistersError):
            read_chip(data)


def test_the_bytes_that_are_registers_are_known():
    from candide.core.chip_registers import registers_at

    chip = _read(_peripheral(_register("CR") + _register("DR", offset="0x20"), "UART", "0x20001000") + _peripheral(_register("X"), "FAR", "0x90000000"))
    assert registers_at(chip, 0x20000F00, 0x101) == "UART" and registers_at(chip, 0x20001020, 1) == "UART" and registers_at(chip, 0x90000000, 4) == "FAR"
    assert registers_at(chip, 0x20000F00, 0x100) == registers_at(chip, 0x20001004, 0x1C) == registers_at(chip, 0x40011000, 64) == ""
    assert registers_at(chip, 0xE000E010, 4) == "the chip"  # the processor's own, which the file leaves out
    for unknown in (None, "no SVD file"):
        assert registers_at(unknown, 0x40011000, 4) == "the chip" and registers_at(unknown, 0x20000000, 256) == registers_at(unknown, 0x08000000, 256) == ""
