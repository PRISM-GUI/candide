"""What fills a program, read from its sections and its names."""

import os
import pathlib
import struct

import pytest

from candide.core import profiles, program_map
from candide.core.profiles import hottest
from candide.core.program_map import NoMap, Section, Symbol

ROOT = pathlib.Path("/work/project")
CODE, DATA, ZEROS = Section(".text", 0x1000, 1000, "Code"), Section(".data", 0x8000, 100, "Variables"), Section(".bss", 0x9000, 500, "Variables at zero")


def _elf(folder, bits, rows):
    """`rows`: name, type, flags, address, size."""
    names = b"\0" + b"".join(name.encode() + b"\0" for name, *_ in rows) + b"names\0"
    header, entry = program_map._HEADERS[bits]
    start = 16 + header.size
    table = start + len(names)
    listed = [entry.pack(*[0] * 10)] + [
        entry.pack(names.index(name.encode() + b"\0"), type_, flags, address, 0, size, 0, 0, 0, 0) for name, type_, flags, address, size in rows
    ] + [entry.pack(names.index(b"names\0"), 3, 0, 0, start, len(names), 0, 0, 0, 0)]
    head = header.pack(2, 40, 1, 0, 0, table, 0, 0, 0, 0, entry.size, len(listed), len(listed) - 1)
    file = folder / "app"
    file.write_bytes(b"\x7fELF" + bytes([bits, 1]) + bytes(10) + head + names + b"".join(listed))
    return file


@pytest.mark.parametrize("bits", [1, 2])
def test_the_sections_the_program_has_in_memory(tmp_path, bits):
    file = _elf(tmp_path, bits, [
        (".text", 1, 6, 0x1000, 900), (".rodata", 1, 2, 0x2000, 80), (".data", 1, 3, 0x3000, 40), (".bss", 8, 3, 0x4000, 400),
        (".tbss", 8, 0x403, 0x4000, 24), (".debug_info", 1, 0, 0, 5000), (".flash_rodata_dummy", 8, 3, 0x2000, 1 << 20),
    ])
    assert [(part.name, part.size, part.kind) for part in program_map.sections(file)] == [
        (".text", 900, "Code"), (".rodata", 80, "Constants"), (".data", 40, "Variables"), (".bss", 400, "Variables at zero"),
    ]


@pytest.mark.parametrize("text", [b"", b"\x7fELF", b"MZ" + bytes(200), b"\x7fELF\x01\x01" + bytes(100), b"\x7fELF\x02\x01" + b"\xff" * 100], ids=["none", "cut", "exe", "zeros", "ones"])
def test_what_is_no_program_is_said(tmp_path, text):
    (tmp_path / "app").write_bytes(text)
    with pytest.raises(NoMap):
        program_map.sections(tmp_path / "app")


def test_names_with_their_sizes():
    lines = ["4096 100 T main", "4200 300 t n::f(int, char)", "4200 300 W n::g()", "4300 0 T label", "36864 40 b buffer", "9000 T no_size", "nm: x"]
    assert program_map.symbols(lines) == [Symbol(4200, 300, "n::f(int, char)"), Symbol(4096, 100, "main"), Symbol(36864, 40, "buffer")]


def test_each_byte_is_counted_once_by_section_file_and_name():
    named = [Symbol(0x1000, 600, "draw"), Symbol(0x1258, 200, "memcpy"), Symbol(0x1320, 100, "main"), Symbol(0x9000, 480, "buffer"), Symbol(0x99, 50, "elsewhere")]
    places = {0x1000: f"{ROOT}/src/draw.c:12", 0x1258: "/opt/libc/memcpy.c:3", 0x1320: f"{ROOT}/main.c:7"}
    found = program_map.program_map("app", [CODE, DATA, ZEROS], named, places, ROOT)
    assert found.total == 1600 and found.unit == "bytes"
    assert dict(found.stacks) == {
        (".text: code", "src/", "src/draw.c", "draw"): 600, (".text: code", "Libraries", "memcpy"): 200, (".text: code", "main.c", "main"): 100,
        (".text: code", "without a name in .text"): 100, (".data: variables", "without a name in .data"): 100,
        (".bss: variables at zero", "buffer"): 480, (".bss: variables at zero", "without a name in .bss"): 20,
    }
    assert found.functions["draw"].line == 12 and pathlib.PurePath(found.functions["draw"].path) == ROOT / "src/draw.c"
    assert hottest(found, ROOT, 1).splitlines()[1] == "600 bytes own (38%), 600 bytes with what is under it (38%): draw, src/draw.c:12"


def test_a_size_that_passes_its_section_is_cut_and_the_smallest_ones_are_together(monkeypatch):
    monkeypatch.setattr(program_map, "_MOST_NAMED", 1)
    named = [Symbol(0x1000, 5000, "huge"), Symbol(0x8000, 60, "a"), Symbol(0x8040, 30, "b")]
    found = program_map.program_map("app", [CODE, DATA], named, {}, ROOT)
    assert found.total == 1090 and dict(found.stacks)[".data: variables", "smaller ones in .data"] == 90


def test_lines_that_addr2line_says():
    said = ["/a b/x.c:12", "/x.c:5 (discriminator 3)", "??:0", "??:?", "/y.c:0", "/y.c:?", "C:/z.c:4", "/p/build/../a.c:3"]
    # A path a program printed, made as this system writes one: only the `..` go.
    assert program_map.said_places(said) == [
        f"{os.path.normpath('/a b/x.c')}:12", f"{os.path.normpath('/x.c')}:5", "", "", "", "",
        f"{os.path.normpath('C:/z.c')}:4", f"{os.path.normpath('/p/a.c')}:3",
    ]


def test_many_bytes_are_said_in_kb():
    few = program_map.program_map("app", [CODE], [], {}, ROOT)
    many = program_map.program_map("app", [Section(".text", 0, 20480, "Code")], [], {}, ROOT)
    assert profiles.drawn(few)[1] == "bytes" and profiles.drawn(many) == ([((".text: code", "without a name in .text"), 20.0)], "KB")
    assert hottest(few, ROOT, 1).startswith("app: 1000 bytes") and hottest(many, ROOT, 1).startswith("app: 20.0 KB")
