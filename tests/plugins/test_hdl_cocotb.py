"""Test benches in Python with cocotb. The real simulators are asked when the FPGA tools are on the PATH."""

import shutil

import pytest
from conftest import write_program

from candide.core.trust import Trust
from candide.core.fpga_tools import suite_dir
from candide.core.languages import Server
from candide.plugins import fpga
from candide.plugins.hdl_cocotb import driven, first_test, messages
from candide.plugins.pytest_tests import has_tests
from candide.plugins.python_lang import _settings
from plugins.test_fpga import new_core

COUNTER = """module counter (input logic clk, input logic reset, output logic [3:0] n);
  always_ff @(posedge clk) if (reset || n == 9) n <= 0; else n <= n + 1;
endmodule
"""
TIMER = """library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
entity counter is port (clk, reset : in std_logic; n : out unsigned(3 downto 0)); end entity;
architecture rtl of counter is
  signal count : unsigned(3 downto 0);
begin
  process (clk) begin
    if rising_edge(clk) then
      if reset = '1' or count = 9 then count <= (others => '0'); else count <= count + 1; end if;
    end if;
  end process;
  n <= count;
end architecture;
"""
TESTS = """import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.reset.value = 1
    await RisingEdge(dut.clk)
    await RisingEdge(dut.clk)
    dut.reset.value = 0


@cocotb.test()
async def counts(dut):
    await start(dut)
    for expected in range(5):
        await RisingEdge(dut.clk)
        assert int(dut.n.value) == expected


@cocotb.test()
async def wraps(dut):
    await start(dut)
    for _ in range(12):
        await RisingEdge(dut.clk)
    assert int(dut.n.value) == 1, "should have wrapped"
"""


@pytest.mark.parametrize("text, line", [
    (TESTS, 13),
    ("import cocotb\n", None),
    ("# @cocotb.test()\nimport cocotb\n", None),
    ("from cocotb import test\n@test()\nasync def a(dut): ...\n", 1),
    ("@test()\ndef a(): ...\n", None),
], ids=["tests", "none", "comment", "by name", "not cocotb"])
def test_a_file_with_cocotbs_tests_is_known(text, line):
    at = first_test(text)
    assert (at if at is None else text.count("\n", 0, at)) == line


@pytest.mark.parametrize("path, top, makefile, module", [
    ("tests/test_uart.py", "top", None, "uart"),
    ("tests/uart_tb.py", "top", None, "uart"),
    ("tests/test_all.py", "top", None, "top"),
    ("tests/test_uart.py", "top", "TOPLEVEL_LANG = verilog\nTOPLEVEL := fifo\n", "fifo"),
    ("tests/test_uart.py", "top", "COCOTB_TOPLEVEL ?= fifo\n", "fifo"),
    ("tests/test_uart.py", "top", "TOPLEVEL = $(DUT)\n", "uart"),
    ("tests/test_all.py", "", None, ""),
])
def test_the_module_a_file_tests_is_found(path, top, makefile, module):
    read = {"tests/Makefile": makefile}.get
    assert driven(path, ["top", "Uart".lower(), "fifo"], top, read) == module


def test_an_error_before_any_test_is_said_where_it_is():
    said = ['Traceback (most recent call last):', '  File "/a/tests/test_uart.py", line 3, in <module>', "    import nothing", "ModuleNotFoundError: No module named 'nothing'"]
    assert messages(said, "tests/test_uart.py") == ["tests/test_uart.py:3:1:error: ModuleNotFoundError: No module named 'nothing'"]


@pytest.mark.parametrize("files, pytests", [
    ({"rtl/counter.sv": COUNTER, "tests/test_counter.py": TESTS}, False),
    ({"rtl/counter.sv": COUNTER, "tests/test_counter.py": TESTS, "tests/test_tool.py": "def test_a(): ...\n"}, True),
    ({"tests/test_counter.py": TESTS}, True),
], ids=["a simulator's", "both", "no design"])
def test_pytest_leaves_what_only_a_simulator_can_run(tmp_path, files, pytests):
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text)
    assert has_tests(tmp_path, list(files)) is pytests


def test_the_editor_knows_the_cocotb_of_the_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDIDE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", str(tmp_path))  # nor those of this machine
    package = suite_dir() / "lib" / "python3.11" / "site-packages" / "cocotb-2.1.0-py3.11-linux-x64.egg"
    package.mkdir(parents=True)
    (suite_dir() / "bin").mkdir()
    write_program(suite_dir() / "bin", "tabbypy3", "")
    project = tmp_path / "chip"
    project.mkdir()
    core = new_core(project)
    server = Server("basedpyright", ("basedpyright-langserver", "--stdio"))
    assert _settings(core, None, server)["python"]["analysis"]["extraPaths"] == []
    (project / "counter.sv").write_text(COUNTER)
    assert _settings(new_core(project), None, server)["python"]["analysis"]["extraPaths"] == [str(package)]


# The real tools


@pytest.fixture
def run(tmp_path):
    if not all(map(shutil.which, ("tabbypy3", "iverilog", "ghdl"))):
        pytest.skip("cocotb is not on the PATH")
    root = tmp_path / "a chip"
    (root / "rtl").mkdir(parents=True)
    (root / "checks").mkdir()
    Trust().trust(root)

    def simulate(design: str, tests: str, **more):
        (root / "rtl" / design).write_text(COUNTER if design.endswith(".sv") else TIMER)
        (root / "checks" / "test_counter.py").write_text(tests)
        core = new_core(root)
        assert fpga.activate(core) is not None
        result = core.commands.run("fpga.simulate", bench="test_counter")
        said = [(fact.location.path, fact.location.range.start.line + 1, fact.message) for fact in core.facts.all("diagnostic") if fact.source != "hdl"]
        return core, result, said

    return simulate


@pytest.mark.parametrize("design", ["counter.sv", "counter.vhd"])
def test_both_languages_are_tested_and_the_waves_are_there(run, design):
    core, result, said = run(design, TESTS)
    assert (result.exit_code, result.errors, said) == (0, 0, [])
    assert core.commands.run("fpga.tests") == ["test_counter"]
    assert core.commands.run("fpga.simulated").ok and "reset" in core.commands.run("fpga.waves")


@pytest.mark.parametrize("design", ["counter.sv", "counter.vhd"])
def test_what_failed_is_said_at_its_line_and_its_time(run, design):
    core, result, said = run(design, TESTS.replace("range(12)", "range(11)"))
    assert result.exit_code and result.failed_tests == ("test_counter",)
    assert said == [("checks/test_counter.py", 27, "wraps: should have wrapped")]
    failed = core.commands.run("fpga.simulated").failed_at
    assert failed is not None and failed.count * 10.0**failed.exponent == pytest.approx(180e-9, abs=15e-9)


def test_a_mistake_in_the_design_is_said_in_it(run):
    core, result, said = run("counter.sv", TESTS)
    source = core.workspace.root / "rtl" / "counter.sv"
    source.write_text(COUNTER.replace("n + 1;", "n + ;"))
    result = core.commands.run("fpga.simulate", bench="test_counter")
    said = [(fact.location.path, fact.location.range.start.line + 1) for fact in core.facts.all("diagnostic") if fact.source != "hdl"]
    assert result.exit_code and ("rtl/counter.sv", 2) in said


def test_a_missing_import_is_said_at_its_line(run):
    _core, result, said = run("counter.sv", "import nothing\n" + TESTS)
    assert result.exit_code and said == [("checks/test_counter.py", 1, "ModuleNotFoundError: No module named 'nothing'")]


def test_a_test_that_never_ends_is_stopped(run):
    core, result, said = run("counter.sv", TESTS + "\n\n@cocotb.test()\nasync def waits(dut):\n    await start(dut)\n    await RisingEdge(dut.n[3].__class__ and dut.reset)\n")
    assert result.exit_code and any("waits" in message for _path, _line, message in said), said
