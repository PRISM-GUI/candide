from candide.plugins.hdl_signals import Place, place_of

VHDL = {
    "src/counter.vhd": "-- count is counted\nentity Counter is\n  port (clk : in bit);\nend entity;\narchitecture a of Counter is\n  signal Count : bit;\nbegin\nend;\n",
    "src/top.vhd": "entity top is\n  port (count : out bit);\nend entity;\narchitecture a of top is\nbegin\n  first : entity work.counter port map (clk => clk);\nend;\n",
    "test/top_tb.vhd": "entity top_tb is\nend entity;\narchitecture t of top_tb is\n  signal clk : bit;\nbegin\n  dut : entity work.top;\nend;\n",
}
VERILOG = {
    "all.v": "module other(input count);\nendmodule\nmodule counter #(parameter W = 4)(input clk);\n  reg [W-1:0] count; // count\nendmodule\n",
    "tb.v": "module tb;\n  reg clk;\n  counter #(.W((2)+(2))) dut (.clk(clk));\nendmodule\n",
}
PYTHON = {
    "a_sim.py": "from amaranth.sim import Simulator\nled = 3\ndut = Blink()\nSimulator(dut)\n",
    "ports.py": "class Ports(Component):\n    lit: Out(1)\n    def __init__(self):\n        super().__init__({\"on\": In(1)})\n",
    "blink.py": "class Blink(Elaboratable):\n    def __init__(self):\n        if self.led == 1: pass\n        self.led = Signal()\n"}


def test_the_labels_lead_to_the_module_that_has_the_signal():
    assert place_of("top_tb.dut.first.count", VHDL) == Place("src/counter.vhd", 5)
    assert place_of("top_tb.dut.count", VHDL) == Place("src/top.vhd", 1)
    assert place_of("top_tb.clk", VHDL) == Place("test/top_tb.vhd", 3)
    assert place_of("tb.dut.count", VERILOG) == Place("all.v", 3)
    assert place_of("tb.clk", VERILOG) == Place("tb.v", 1)


def test_modules_not_known_are_passed_over():
    assert place_of("TOP.tb.dut.count", VERILOG) == Place("all.v", 3)
    assert place_of("top_tb.dut.gen(0).first.count", VHDL) == Place("src/counter.vhd", 5)


def test_in_python_it_is_where_the_signal_is_set():
    assert place_of("bench.top.led", PYTHON) == Place("blink.py", 3)
    assert place_of("bench.top.lit", PYTHON) == Place("ports.py", 1)
    assert place_of("bench.top.on", PYTHON) == Place("ports.py", 3)


def test_a_signal_that_no_file_names_has_no_place():
    assert place_of("tb.dut.n12", VERILOG) is None
    assert place_of("tb.dut.a(b", VERILOG) is None
