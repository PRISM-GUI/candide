"""The text of a first test bench, read by the real compilers where they are installed."""

import shutil
import subprocess

import pytest

from candide.plugins.hdl_new_bench import Port, header_of, new_bench
from candide.plugins.hdl_project import ProjectError

BLINKY = "module blinky (\n  input clk, // the board's\n  input button,\n  output led\n);\nendmodule\n"
FIFO = """
module fifo #(parameter WIDTH = 8, parameter integer DEPTH = (2 * 8)) (
  input  wire              clk_i, rst_ni,
  input  logic signed [WIDTH-1:0] data, other,
  output reg  [3:0] level = 0,
  inout pad
);
endmodule
"""
OLD = "module old (clk, reset, d, q);\n  parameter N = 4;\n  input clk, reset;\n  input [N-1:0] d;\n  output reg [N-1:0] q;\nendmodule\n"
COUNTER = """library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

entity Counter is
  generic (WIDTH : positive := 4; FAST : boolean := false);
  port (
    clk, reset_n : in std_logic;  -- a comment; with a semicolon
    limit : in unsigned(WIDTH - 1 downto 0) := (others => '1');
    count : out unsigned(WIDTH - 1 downto 0);
    done  : out std_logic
  );
end entity;
architecture rtl of Counter is
  signal n : unsigned(WIDTH - 1 downto 0);
begin
  process (clk) begin
    if rising_edge(clk) then
      n <= n + 1;
      if reset_n = '0' then n <= (others => '0'); end if;
    end if;
  end process;
  count <= n;
  done <= '1' when n = limit else '0';
end architecture;
"""


def test_the_ports_of_a_module_are_read_as_they_are_written():
    assert header_of("a.v", BLINKY, "blinky").ports == (Port("clk", "in", ""), Port("button", "in", ""), Port("led", "out", ""))
    fifo = header_of("a.sv", FIFO, "fifo")
    assert fifo.values == (("WIDTH", "", "8"), ("DEPTH", "", "(2 * 8)"))
    assert fifo.ports == (
        Port("clk_i", "in", ""), Port("rst_ni", "in", ""), Port("data", "in", "signed [WIDTH-1:0]"), Port("other", "in", "signed [WIDTH-1:0]"),
        Port("level", "out", "[3:0]"), Port("pad", "inout", ""),
    )
    assert [port.name for port in fifo.clocks()] == ["clk_i"] and [port.name for port in fifo.resets()] == ["rst_ni"]


def test_the_ports_declared_below_the_header_are_read_too():
    old = header_of("old.v", OLD, "old")
    assert old.values == (("N", "", "4"),)
    assert old.ports == (Port("clk", "in", ""), Port("reset", "in", ""), Port("d", "in", "[N-1:0]"), Port("q", "out", "[N-1:0]"))


def test_a_file_that_has_no_endmodule_yet_is_read_to_its_last_line():
    text = "module counter (clk, d);\n  parameter N = 4;\n  input clk;\n  output [N-1:0] d;"
    header = header_of("counter.v", text, "counter")
    assert header.values == (("N", "", "4"),)
    assert header.ports == (Port("clk", "in", ""), Port("d", "out", "[N-1:0]"))


def test_the_ports_of_an_entity():
    counter = header_of("a.vhd", COUNTER, "counter")
    assert counter.values == (("WIDTH", "positive", "4"), ("FAST", "boolean", "false"))
    assert [port.name for port in counter.ports] == ["clk", "reset_n", "limit", "count", "done"]
    assert counter.ports[2] == Port("limit", "in", "unsigned(WIDTH - 1 downto 0)")
    assert counter.context[0] == "library ieee;" and len(counter.context) == 3


def test_a_bench_drives_the_clock_and_lets_go_of_the_reset():
    text = new_bench("blinky.v", BLINKY, "blinky")
    assert "always #5 clk = ~clk;" in text and "reg button = 0;" in text and "wire led;" in text
    assert "module blinky_tb;" in text and "$finish;" in text and "reset" not in text
    old = new_bench("old.v", OLD, "old")
    assert old.index(" reset = 1;") < old.index("repeat (2)") < old.index("    reset = 0;")
    fifo = new_bench("fifo.sv", FIFO, "fifo")
    assert fifo.index("    rst_ni = 0;") < fifo.index("rst_ni = 1;") and "fifo #(.WIDTH(WIDTH), .DEPTH(DEPTH)) dut (" in fifo


def test_a_port_with_a_type_of_its_own_keeps_it():
    text = "module m(input clk, input pkg::state_t state, input int n, output state_t [1:0] next);\nendmodule"
    assert [port.type for port in header_of("m.sv", text, "m").ports] == ["", "pkg::state_t", "int", "state_t [1:0]"]
    said = new_bench("m.sv", text, "m")
    assert "  pkg::state_t state;" in said and "  state_t [1:0] next;" in said


def test_a_module_without_a_clock_is_given_time():
    text = new_bench("a.v", "module inv(input a, output b); assign b = ~a; endmodule\n", "inv")
    assert "always" not in text and "#1000;" in text


@pytest.mark.parametrize("path, text, name, why", [
    ("a.v", "module tb; endmodule", "tb", "a test bench already"), ("a.v", BLINKY, "other", "no module other"), ("a.vhd", COUNTER, "other", "no entity other"),
    ("a.vhd", COUNTER.replace(" := 4", ""), "Counter", "no value to WIDTH"), ("a.sv", "module m(bus.master b);\nendmodule", "m", "cannot read: bus.master b"),
    ("a.sv", "module m(input clk, input a [3:0]);\nendmodule", "m", "cannot read: input a"),
])
def test_what_it_cannot_write_is_said(path, text, name, why):
    with pytest.raises(ProjectError, match=why):
        new_bench(path, text, name)


@pytest.mark.parametrize("path, text, name", [("blinky.v", BLINKY, "blinky"), ("fifo.sv", FIFO, "fifo"), ("old.v", OLD, "old"), ("counter.vhd", COUNTER, "Counter")])
def test_the_real_compilers_take_it(tmp_path, path, text, name):
    vhdl = path.endswith(".vhd")
    if shutil.which("ghdl" if vhdl else "iverilog") is None:
        pytest.skip("the compiler is not here")
    bench = f"{name}_tb.{path.rpartition('.')[2]}"
    (tmp_path / path).write_text(text)
    (tmp_path / bench).write_text(new_bench(path, text, name))
    run = lambda *argv: subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    if vhdl:
        done = [run("ghdl", "-a", "--std=08", path, bench), run("ghdl", "--elab-run", "--std=08", f"{name}_tb", "--stop-time=1ms")]
    else:
        done = [run("iverilog", "-g2012", "-Wall", "-o", "out", path, bench), run("vvp", "-n", "out")]
    assert [each.returncode for each in done] == [0, 0], [each.stdout + each.stderr for each in done]
    assert "error" not in "".join(each.stdout + each.stderr for each in done)
