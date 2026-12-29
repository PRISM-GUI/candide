import os
import shutil
import struct
import subprocess
from collections import Counter

import pytest

from candide.core import hot_lines, perf, profiles


def test_lines_are_written_beside_the_stacks_and_read_back_the_hottest_first():
    text = hot_lines.written(Counter({("/p/a b.py", 3): 2000, ("/p/c.py", 7): 5000})) + "main;f 7000\n"
    stacks, lines = hot_lines.split(text)
    assert stacks == "main;f 7000\n"
    assert hot_lines.read(lines, 1e6) == (hot_lines.Line("/p/c.py", 7, 0.005), hot_lines.Line("/p/a b.py", 3, 0.002))
    profile = profiles.read(text, "x", unit="s", per_unit=1e6)
    assert profile.total == 0.007 and [each.line for each in profile.lines] == [7, 3]


def test_the_same_line_of_two_processes_counts_once_and_what_is_no_line_is_passed_over():
    assert hot_lines.read("# line a.py:3 10\n# line a.py:3 5\n# line a.py 5\n# line a.py:x 5\n# line a.py:3 -5\nf 3\n", 1) == (hot_lines.Line("a.py", 3, 15.0),)


def test_what_addr2line_answers_is_a_chain_for_each_address():
    said = ["0x00000000004005aa", "/usr/include/c++/16/cmath:476 (discriminator 3)", "/p/build/../src/hot.cpp:7", "0x401", "??:0", "0x402", "/p/a.cpp:?"]
    # A path a program printed, made as this system writes one: only the `..` go.
    assert hot_lines.places(said) == {
        0x4005AA: [(os.path.normpath("/usr/include/c++/16/cmath"), 476), (os.path.normpath("/p/src/hot.cpp"), 7)], 0x401: [], 0x402: [],
    }


def test_a_file_that_is_no_program_has_no_addresses(tmp_path):
    for name, data in (("text", b"hello"), ("short", b"\x7fELF\x02\x01"), ("odd", b"\x7fELF\x09\x01" + bytes(58)), ("empty", b"")):
        (tmp_path / name).write_bytes(data)
        assert hot_lines.loaded_at(tmp_path / name)(0) is None
    assert hot_lines.loaded_at(tmp_path / "missing")(0) is None


def test_an_offset_in_a_32_bit_program_leads_to_its_address(tmp_path):
    """An ELF32 header says where its segments are: in 32 bits, past e_entry, the fields are four bytes each."""
    header = bytearray(b"\x7fELF\x01\x01" + bytes(10) + struct.pack("<HHIIIIIHHH", 2, 3, 1, 0x08048000, 0, 0, 0, 0, 32, 1))
    header[28:32] = struct.pack("<I", len(header))  # e_phoff: the segment table begins after the header
    segment = struct.pack("<8I", 1, 0, 0x08048000, 0x08048000, 0x1000, 0x1000, 5, 0x1000)
    (tmp_path / "a").write_bytes(bytes(header) + segment)

    address_of = hot_lines.loaded_at(tmp_path / "a")

    assert address_of(0x10) == 0x08048000 + 0x10
    assert address_of(0x2000) is None


@pytest.mark.skipif(not (shutil.which("g++") and shutil.which("nm") and shutil.which("addr2line")), reason="needs GCC and binutils")
@pytest.mark.parametrize("flags", [["-no-pie"], ["-pie", "-fPIE"]], ids=["fixed", "movable"])
def test_an_offset_in_a_real_program_leads_to_its_line(tmp_path, flags):
    program = "a.exe" if os.name == "nt" else "a"  # a program's file is named otherwise on Windows
    (tmp_path / "a.cpp").write_text("volatile int n;\n\nint main() {\n    n = 3;\n    return n;\n}\n")
    subprocess.run(["g++", "-g", *flags, "a.cpp", "-o", program], cwd=tmp_path, check=True)
    if (tmp_path / program).read_bytes()[:4] != b"\x7fELF":
        pytest.skip("this compiler makes no ELF program, whose offsets say no address")
    named = subprocess.run(["nm", program], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    main = next(int(line.split()[0], 16) for line in named.splitlines() if line.endswith(" T main"))
    address_of = hot_lines.loaded_at(tmp_path / program)
    offset = next(offset for offset in range((tmp_path / program).stat().st_size) if address_of(offset) == main)
    said = subprocess.run(["addr2line", "-a", "-i", "-e", program, hex(address_of(offset))], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    ((path, line),) = hot_lines.places(said.splitlines())[main]
    assert path.endswith("a.cpp") and line == 3


def test_each_sample_is_kept_with_its_places_in_what_is_ours():
    reader = perf.Reader(lambda file: file == "/p/prog")
    said = (
        "prog 1 \n\t 7f1 sqrt (/usr/lib64/libm.so.6+0x10)\n\t 401 weigh(int) (/p/prog+0x574)\n\t 402 main (/p/prog+0x600)\n\n"
        "prog 1 \n\t 401 weigh(int) (/p/prog+0x574)\n\t 402 main (/p/prog+0x600)\n\n"
        "prog 1 \n\t ff1 tick ([kernel.kallsyms])\n\n"
    )
    for line in said.splitlines():
        reader.line(line)
    # What called another is on the line of the call: the byte before where it goes on.
    assert reader.hits == {(("/p/prog", 0x573), ("/p/prog", 0x5FF)): 1, (("/p/prog", 0x574), ("/p/prog", 0x5FF)): 1}
    assert "prog;main;weigh(int);sqrt 1001" in reader.folded().splitlines()
