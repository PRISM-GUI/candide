"""A test bench in Verilog for modules in VHDL: which of them it uses, with which generics, and what Icarus is given."""

import pytest

from candide.core.vcd import read_vcd
from candide.core.waves_view import first_signals
from candide.plugins.hdl_bench import Converted, set_aside, used_entities
from candide.plugins.hdl_mixed import entities_of
from candide.plugins.hdl_project import VHDL_RULES, Bench, ProjectError
from candide.plugins.hdl_simulation import simulation

COUNTER = """library ieee; use ieee.std_logic_1164.all;
entity Counter is
  generic (WIDTH : positive := 4; Wrap : boolean := true; Start : std_logic_vector(3 downto 0) := "0000"; Name : string := "a");
  port (Clk : in std_logic);
end entity;
"""
STEP = "entity step is port (a : in bit); end entity;\n"
BENCH = "module tb;\n  // Unused u0 ();\n  Counter #(.WIDTH(8)) dut (.Clk(clk));\n  helper h (clk);\nendmodule\n"


def _used(bench=BENCH, **files):
    texts = {"test/tb.v": bench, "src/Counter.vhd": COUNTER, "src/step.vhd": STEP, **{f"src/{name}.v": text for name, text in files.items()}}
    return used_entities("test/tb.v", texts, entities_of(texts))


def test_the_modules_in_vhdl_a_bench_uses_with_their_generics():
    assert _used() == [Converted("Counter", "counter", (("WIDTH", "8"),), ("WIDTH",))]


def test_those_of_the_verilog_modules_it_uses_too_and_of_no_others():
    helper, other = "module helper(input c);\n  step s (.a(c));\nendmodule\n", "module other;\n  unknown x();\n  step2 y();\nendmodule\n"
    assert [each.name for each in _used(helper=helper, other=other)] == ["Counter", "step"]


@pytest.mark.parametrize(("given", "wanted"), [
    ("#(8)", (("WIDTH", "8"),)),
    ("#(8, 0)", (("WIDTH", "8"), ("Wrap", "false"))),
    ("#(.WIDTH (8'd12), .Wrap(1'b1))", (("WIDTH", "12"), ("Wrap", "true"))),
    ("#(.WIDTH(W))", (("WIDTH", "16"),)),
    ("#(.Start(4'hA))", (("Start", "1010"),)),
    ('#(.Name("b c"))', (("Name", "b c"),)),
    ("", ()),
])
def test_values_are_given_as_ghdl_takes_them(given, wanted):
    bench = f"module tb;\n  localparam W = 16;\n  Counter {given} dut (.Clk(clk));\nendmodule\n"
    assert _used(bench)[0].generics == wanted


def test_what_a_place_gives_is_declared_up_to_it():
    """Those the bench does not give would be in the waves, with a value they have not."""
    assert _used("module tb; Counter #(8, 0) dut (); endmodule")[0].parameters == ("WIDTH", "Wrap")
    assert _used("module tb; Counter #(.Wrap(0)) dut (); endmodule")[0].parameters == ("Wrap",)


def test_the_names_ghdl_made_up_are_put_together_after_the_others(tmp_path):
    waves = tmp_path / "tb.vcd"
    head = "$timescale 1ps $end\n$scope module tb $end\n$var wire 1 ! clk $end\n$scope module dut $end\n"
    waves.write_text(
        f"{head}$var wire 8 \" n12 [7:0] $end\n$var reg 8 # count [7:0] $end\n$var wire 1 $ n3 $end\n$var wire 8 % \\s.y  [7:0] $end\n"
        "$upscope $end\n$upscope $end\n$enddefinitions $end\n#0\nb1 \"\nb0 #\n0$\n"
    )
    set_aside(waves, frozenset({"n3"}))
    signals = {signal.path: signal.trace.values for signal in read_vcd(waves).signals}
    assert list(signals) == ["tb.clk", "tb.dut.count", "tb.dut.n3", "made_by_GHDL.tb.dut.n12", "made_by_GHDL.tb.dut.\\s.y"]
    assert signals["made_by_GHDL.tb.dut.n12"] == ["1"]
    assert [signal.path for signal in first_signals(read_vcd(waves))] == ["tb.clk", "tb.dut.count", "tb.dut.n3"]
    before = waves.read_bytes()
    set_aside(waves, frozenset({"n3"}))
    assert waves.read_bytes() == before
    waves.write_text(head)  # cut short
    set_aside(waves, frozenset())
    assert waves.read_text() == head


@pytest.mark.parametrize(("bench", "said"), [
    ("module tb; Counter #(.WIDTH(W + 1)) dut (); endmodule", "a number"),
    ("module tb; Counter #(.DEPTH(1)) dut (); endmodule", "no generic DEPTH"),
    ("module tb; Counter #(.WIDTH(1)) a (); Counter #(.WIDTH(2)) b (); endmodule", "two places"),
    ("module tb; Counter #(.WIDTH('1)) dut (); endmodule", "a number"),
])
def test_what_cannot_be_given_is_said(bench, said):
    with pytest.raises(ProjectError, match=said):
        _used(bench)


def test_a_module_in_verilog_of_the_same_name_is_the_one_used():
    assert _used("module tb; step s (); endmodule\n", step="module step(input a); endmodule\n") == []


def _made(tmp_path, bench_path="test/tb.v", **texts):
    said = {"test/tb.v": BENCH, "src/Counter.vhd": COUNTER, "src/helper.v": "module helper(input c); endmodule\n", **texts}
    for path, text in said.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    return simulation(tmp_path, Bench("tb", bench_path, 0), list(said), "2 us", str, lambda path: path.read_text())


def test_ghdl_makes_verilog_of_them_and_icarus_reads_it_with_the_bench(tmp_path):
    made = _made(tmp_path)
    steps = iter(made.compiled)
    assert next(steps) == (
        "ghdl", "synth", *VHDL_RULES, "--workdir=build/sim/tb", "--out=verilog", "-Wno-binding", "-gWIDTH=8",
        "-o=build/sim/tb/counter.v", "src/Counter.vhd", "-e", "counter",
    )
    folder = tmp_path / made.folder
    folder.mkdir(parents=True)
    (folder / "counter.v").write_text("module step_B\n  (input a);\nendmodule\n\nmodule counter\n  (input Clk);\nendmodule\n")
    compiled = next(steps)
    assert compiled[0] == "iverilog" and "build/sim/tb/vhdl.v" in compiled and "test/tb.v" in compiled
    assert (folder / "vhdl.v").read_text() == "module Counter #(parameter WIDTH = 0)\n  (input Clk);\nendmodule\nmodule step_B\n  (input a);\nendmodule\n\n"
    assert next(steps, None) is None and made.run[0] == "vvp"


def test_what_two_of_them_use_is_there_once(tmp_path):
    made = _made(tmp_path, **{"src/step.vhd": STEP, "src/helper.v": "module helper(input c); step s(c); endmodule\n"})
    steps = iter(made.compiled)
    folder = tmp_path / made.folder
    folder.mkdir(parents=True)
    for name in ("counter", "step"):
        assert next(steps)[-1] == name
        (folder / f"{name}.v").write_text(f"module same\n  (input a);\nendmodule\n\nmodule {name}\n  (input Clk);\nendmodule\n")
    next(steps)
    assert (folder / "vhdl.v").read_text().count("module same") == 1


def test_a_bench_in_vhdl_cannot_use_a_module_in_verilog(tmp_path):
    bench = "entity tb is end entity;\narchitecture t of tb is\n  component helper is port (c : in bit); end component;\nbegin\n  u : helper port map (c);\nend;\n"
    with pytest.raises(ProjectError, match="helper is in Verilog.*test bench in Verilog"):
        _made(tmp_path, "test/tb.vhd", **{"test/tb.vhd": bench})
    assert _made(tmp_path, "test/tb.vhd", **{"test/tb.vhd": "entity tb is end entity; -- helper\n"}).run[0] == "ghdl"
