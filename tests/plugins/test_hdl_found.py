"""A folder of Verilog or VHDL files without a fpga.toml: its test benches, its top module, and the files that each needs."""

import pathlib

import pytest

from candide.plugins.hdl_found import MOST_FOUND, found_in, has_hardware

BLINKY = "module blinky (input clk, output led);\n  divider #(.N(24)) d (.clk(clk), .q(led));\nendmodule\n"
DIVIDER = "module divider #(parameter N = 2) (input clk, output q);\nendmodule\n"
BENCH = "`timescale 1ns/1ps\nmodule blinky_tb;\n  blinky dut (.clk(clk), .led(led)); // not other\nendmodule\n"


def _found(texts):
    root = pathlib.Path("/project")
    return found_in(root, list(texts), lambda path: texts.get(path.relative_to(root).as_posix()))


def test_the_top_module_is_the_one_no_other_uses():
    found = _found({"blinky.v": BLINKY, "blinky_tb.v": BENCH, "divider.v": DIVIDER})
    assert (found.top, found.sources, found.tests, found.no_top) == ("blinky", ("blinky.v", "divider.v"), ("blinky_tb.v",), "")
    assert found.needs == {"blinky_tb.v": ("blinky.v", "blinky_tb.v", "divider.v")}


def test_each_lesson_of_a_course_has_its_own_modules():
    found = _found({f"{lesson}/{name}": text for lesson in ("one", "two") for name, text in (("blinky.v", BLINKY), ("d.v", DIVIDER), ("tb.v", BENCH))})
    assert found.needs == {f"{lesson}/tb.v": (f"{lesson}/blinky.v", f"{lesson}/d.v", f"{lesson}/tb.v") for lesson in ("one", "two")}
    assert found.top == "" and "blinky (one/blinky.v) or blinky (two/blinky.v)" in found.no_top and 'top = "..."' in found.no_top


def test_a_bench_in_the_file_of_its_design():
    found = _found({"all.v": BLINKY + DIVIDER + BENCH})
    assert (found.top, found.sources, found.tests) == ("blinky", ("all.v",), ("all.v",))


def test_among_several_the_one_called_top_is_it():
    found = _found({"a.v": "module alone (input x);\nendmodule\n", "top.v": "module top (input clk);\nendmodule\n"})
    assert found.top == "top" and found.sources == ("top.v",)


VHDL = {
    "types.vhd": "package types is\n  type t is (a, b);\nend package;\n",
    "Counter.vhd": "library ieee;\nuse work.types.all;\nentity Counter is\n  port (clk : in bit);\nend entity;\narchitecture rtl of Counter is\nbegin\nend architecture;\n",
    "board.vhd": "entity board is\n  port (clk : in bit);\nend entity board;\narchitecture rtl of board is\nbegin\n  c : entity work.counter port map (clk);\nend architecture;\n",
    "tb.vhd": "entity tb is\nend entity;\narchitecture sim of tb is\nbegin\n  c : entity work.COUNTER port map (clk);\nend architecture;\n",
    "other.vhd": "package other is\nend package;\n",
}


def test_vhdl_minds_no_case_and_takes_the_packages():
    found = _found(VHDL)
    assert (found.top, found.sources) == ("board", ("types.vhd", "Counter.vhd", "board.vhd"))
    assert found.needs == {"tb.vhd": ("types.vhd", "Counter.vhd", "tb.vhd")}


def test_a_package_of_systemverilog_is_compiled_first():
    found = _found({"a.sv": "module a import p::*; (input clk);\nendmodule\n", "p.sv": "package p;\nendpackage\n"})
    assert found.top == "a" and found.sources == ("p.sv", "a.sv")


def test_names_that_glob_would_read_are_kept():
    assert _found({"a[1].v": DIVIDER}).sources == ("a[[]1].v",)


@pytest.mark.parametrize("texts, there", [
    ({"a.v": DIVIDER}, True),
    ({"a.vhd": VHDL["board.vhd"]}, True),
    ({"proof.v": "Theorem x : forall n, n = n.\nProof. auto. Qed.\n"}, False),  # Coq has the same ending
    ({"bus.sv": "interface bus #(parameter W = 8) (input clk);\nendinterface\n"}, True),
    ({"svelte.sv": "<script lang=\"ts\">\n  interface Props {\n    title: string\n  }\n</script>\n"}, False),  # Vim's test of its syntax
    ({"a.py": "x = 1\n"}, False),
    ({f"m{i}.v": DIVIDER for i in range(MOST_FOUND + 1)}, False),
])  # fmt: skip
def test_whether_a_folder_has_a_design(texts, there):
    root = pathlib.Path("/project")
    assert has_hardware(root, list(texts), lambda path: texts.get(path.relative_to(root).as_posix())) is there


_KIT = "package kit is\n  component adder is port (a : in bit); end component;\n  component filter is port (a : in bit); end component;\nend package;\n"
_PART = "entity {0} is port (a : in bit); end entity;\narchitecture r of {0} is begin end;\n"


def test_a_package_that_names_components_needs_none_of_them():
    top = "use work.kit.all;\nentity chip is port (a : in bit); end entity;\narchitecture r of chip is begin\n  u : adder port map (a);\nend;\n"
    texts = {"kit.vhd": _KIT, "adder.vhd": _PART.format("adder"), "filter.vhd": _PART.format("filter"), "chip.vhd": top}
    assert _found({**texts, "chip_tb.vhd": "entity chip_tb is end entity;\narchitecture s of chip_tb is begin\n  u : entity work.chip port map (a);\nend;\n"}).needs == {
        "chip_tb.vhd": ("kit.vhd", "adder.vhd", "chip.vhd", "chip_tb.vhd")}


def test_what_a_library_has_for_others_is_no_top_module():
    top = "library parts;\nuse parts.kit.all;\nentity chip is port (a : in bit); end entity;\narchitecture r of chip is begin\n  u : adder port map (a);\nend;\n"
    found = _found({"parts/kit.vhd": _KIT, "parts/adder.vhd": _PART.format("adder"), "parts/filter.vhd": _PART.format("filter"), "chip.vhd": top})
    assert (found.top, found.sources) == ("chip", ("parts/kit.vhd", "chip.vhd", "parts/adder.vhd"))
