import os
import pathlib
import struct

import pytest

from candide.core.board_addresses import BoardAddresses, code_places, told
from conftest import write_program

ANSWER = """0x400d1234
crash
{root}/main/main.c:12 (discriminator 3)
app_main
{root}/main/main.c:30
0x400d2000
vTaskStart
/esp/freertos/port.c:9
0x400d3000
??
??:0
0x400d4000
of_assembly
??:?
"""


def _program(folder: pathlib.Path) -> pathlib.Path:
    """The head of an ESP32's: code at 0x400d0000, data at 0x3ffb0000."""
    head = struct.pack("<4sBB10xHHIIIII6H", b"\x7fELF", 1, 1, 2, 94, 1, 0, 52, 0, 0, 52, 32, 2, 0, 0, 0)
    rows = [struct.pack("<8I", 1, 0, address, address, 0x10000, 0x10000, flags, 4) for address, flags in ((0x400D0000, 5), (0x3FFB0000, 6))]
    (folder / "app.elf").write_bytes(head + b"".join(rows))
    return folder / "app.elf"


def test_an_address_has_the_function_it_is_in_and_those_that_one_is_put_into(tmp_path):
    assert told(ANSWER.format(root=tmp_path), tmp_path) == [
        ["  0x400d1234  crash  main/main.c:12", "  0x400d1234  inlined in app_main  main/main.c:30"],
        ["  0x400d2000  vTaskStart  /esp/freertos/port.c:9"], [], ["  0x400d4000  of_assembly"],
    ]


def test_only_what_is_code_is(tmp_path):
    assert code_places(_program(tmp_path)) == [(0x400D0000, 0x400E0000)]


@pytest.fixture
def tools(tmp_path):
    answer = "import sys, pathlib\nasked = sys.argv[7:]\n" \
        f"with open({str(tmp_path / 'asked')!r}, 'a') as log: log.write(' '.join(asked) + '\\n')\n" \
        "for each in asked: print(f'{int(each, 16):#010x}\\nf\\n/x/a.c:7')\n"
    (tmp_path / "bin").mkdir()
    write_program(tmp_path / "bin", "xtensa-esp32-elf-addr2line", answer)
    return str(tmp_path / "bin" / "xtensa-esp32-elf-gcc")


@pytest.mark.skipif(os.name == "nt", reason="the tool is a script")
def test_the_lines_of_a_crash_are_followed_by_what_they_mean(tmp_path, tools):
    program = _program(tmp_path)
    explained = BoardAddresses(tmp_path, lambda: (program, [tools]))
    crash = "Backtrace: 0x400d1234:0x3ffb0010 0x400d5678:0x3ffb0030"
    assert explained(["hello", crash]) == ["hello", crash, "  0x400d1234  f  /x/a.c:7", "  0x400d5678  f  /x/a.c:7"]
    explained([crash, "at 0x400d9999"])
    asked = lambda: (tmp_path / "asked").read_text().splitlines()  # noqa: E731
    assert asked() == ["0x400d1234 0x400d5678", "0x400d9999"]  # once each
    os.utime(program, (1, 1))
    explained([crash])
    assert len(asked()) == 3  # another program


def test_what_the_board_wrote_is_kept_whatever_goes_wrong(tmp_path):
    lines = ["PC 0x400d1234"]

    def raises():
        raise RuntimeError("no build")

    for program in (lambda: None, lambda: (tmp_path / "none.elf", []), raises):
        assert BoardAddresses(tmp_path, program)(lines) == lines
    (tmp_path / "short.elf").write_bytes(b"\x7fELF")
    assert BoardAddresses(tmp_path, lambda: (tmp_path / "short.elf", []))(lines) == lines
