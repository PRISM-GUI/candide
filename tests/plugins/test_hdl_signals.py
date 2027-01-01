from candide.plugins import hdl_signals
from candide.plugins.hdl_signals import Place, places_of, value_names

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


def place_of(signal, texts):
    places = places_of(signal, texts)
    assert len(places) <= 1, places
    return places[0] if places else None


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


AMARANTH = {
    "bench.py": "from amaranth.sim import Simulator\ndut = Top()\nsim = Simulator(dut)\nsim.run()\n",
    "uart.py": "class Uart(Elaboratable):\n    def __init__(self):\n        self.busy = Signal()\n",
    "blink.py": "class Blink(Elaboratable):\n    def __init__(self):\n        self.busy = Signal()\n",
    "top.py": "class Top(Elaboratable):\n    def __init__(self):\n        self.serial = Uart()\n    def elaborate(self, platform):\n"
    "        m.submodules.serial = self.serial\n        m.submodules['led'] = led = DomainRenamer('x')(Blink())\n        m.submodules += Uart()\n",
}


def test_in_python_the_labels_of_the_submodules_lead_to_the_class():
    assert place_of("bench.top.serial.busy", AMARANTH) == Place("uart.py", 2)
    assert place_of("bench.top.led.busy", AMARANTH) == Place("blink.py", 2)
    assert place_of("bench.top.led", AMARANTH) == Place("top.py", 5)


def test_what_the_labels_do_not_tell_is_said_for_each_module():
    places = places_of("bench.top.U$0.busy", AMARANTH)
    assert places == [Place("uart.py", 2), Place("blink.py", 2)] and [place.module for place in places] == ["Uart", "Blink"]
    assert places_of("busy", AMARANTH) == places  # Migen's waves name no module


def test_a_module_written_twice_gives_both():
    twice = {**VHDL, "sim/counter.vhd": VHDL["src/counter.vhd"]}
    assert places_of("top_tb.dut.first.clk", twice) == [Place("src/counter.vhd", 2), Place("sim/counter.vhd", 2)]


def test_an_architecture_in_another_file_is_the_same_module():
    entity, _, body = VHDL["src/counter.vhd"].partition("architecture")
    apart = {**VHDL, "src/counter.vhd": entity, "src/rtl.vhd": "architecture" + body}
    assert place_of("top_tb.dut.first.count", apart) == Place("src/rtl.vhd", 1)
    assert place_of("top_tb.dut.first.clk", apart) == Place("src/counter.vhd", 2)


def test_where_it_is_declared_comes_before_where_it_is_used():
    used = {"a.v": "module a(input clk);\n  b one (.count(clk));\n  wire [3:0] n,\n    count;\nendmodule\nmodule c;\n  assign x = count;\nendmodule\n"}
    assert place_of("a.count", used) == Place("a.v", 3)
    assert place_of("a.x", used) == Place("a.v", 6)


def test_a_signal_that_no_file_names_has_no_place():
    assert place_of("tb.dut.n12", VERILOG) is None
    assert place_of("tb.dut.a(b", VERILOG) is None


def test_the_names_of_a_verilog_machine_are_found_from_the_test_bench():
    texts = {
        "sender.v": "module sender(input clk);\n  localparam IDLE = 2'd0, DATA = 2'd2;  // localparam FAKE = 1\n  reg [1:0] state;\n  reg [3:0] count;\n"
        "  always @(posedge clk) case (state)\n    IDLE: state <= DATA;\n    DATA: state <= IDLE;\n  endcase\nendmodule\n",
        "sender_tb.v": "module sender_tb;\n  sender dut(.clk(clk));\nendmodule\n",
    }
    assert value_names(["sender_tb.dut.state", "sender_tb.dut.count", "sender_tb.dut.nothing"], texts) == {"sender_tb.dut.state": {0: "IDLE", 2: "DATA"}}


def test_a_signal_that_two_modules_may_have_gets_no_names():
    one = "module {0};\n  localparam A = 0, B = 1;\n  reg [1:0] state;\n  always @* case (state) A: state = B; B: state = A; endcase\nendmodule\n"
    assert value_names(["elsewhere.state"], {"a.v": one.format("one"), "b.v": one.format("two")}) == {}


_MACHINE = "  reg [1:0] state;\n  always @(posedge clk) case (state)\n    IDLE: state <= RUN;\n    RUN: state <= IDLE;\n  endcase\nendmodule\n"


def test_the_names_of_a_package_and_of_an_included_file():
    types = "package types;\n  typedef enum logic [1:0] {IDLE, RUN} state_t;\nendpackage\npackage others;\n  localparam IDLE = 3;\nendpackage\n"
    texts = {"types.sv": types, "a.sv": "import types::*;\nmodule a(input clk);\n" + _MACHINE}
    assert value_names(["a.state"], texts) == {"a.state": {0: "IDLE", 1: "RUN"}}
    assert value_names(["a.state"], {**texts, "twice.sv": types}) == {}  # which one it is, is not known
    texts = {"inc/names.vh": "localparam IDLE = 1, RUN = 2;\n", "a.v": '`include "names.vh"\nmodule a(input clk);\n' + _MACHINE}
    assert value_names(["a.state"], texts) == {"a.state": {1: "IDLE", 2: "RUN"}}


def test_the_names_of_a_vhdl_package():
    texts = {
        "types.vhd": "package types is\n  type state_t is (idle, run);\nend package;\npackage body types is\nend;\n",
        "a.vhd": "library ieee;\nuse work.types.all;\nentity a is\nend;\narchitecture rtl of a is\n  signal state : state_t;\nbegin\nend;\n",
    }
    assert value_names(["a.state"], texts) == {"a.state": {0: "idle", 1: "run"}}


def test_files_that_do_not_speak_of_the_signal_are_not_read_through(monkeypatch):
    """Seen on 2027-01-01: a suite of tools in the project, and an answer after minutes."""
    read, real = [], hdl_signals.without_comments
    monkeypatch.setattr(hdl_signals, "without_comments", lambda path, text: read.append(path) or real(path, text))
    suite = {f"suite/{number}.v": f"module cell{number}(input a);\nendmodule\n" for number in range(100)}
    assert place_of("tb.dut.count", VERILOG | suite) == Place("all.v", 3)
    assert value_names(iter(["tb.dut.count"]), VERILOG | suite) == {}
    assert set(read) == set(VERILOG)
