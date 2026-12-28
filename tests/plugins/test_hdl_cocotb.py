"""Test benches in Python with cocotb. The real simulators are asked when the FPGA tools are on the PATH."""

import json
import shutil

import pytest
from conftest import write_program

from candide.core.trust import Trust
from candide.core.fpga_tools import suite_dir
from candide.core.languages import Server
from candide.plugins import fpga
from candide.plugins.hdl_cocotb import driven, first_test, messages, only_of, results_of, written_in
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
    ("from cocotb import test\n@test\nasync def a(dut): ...\n", 1),
    ("@test()\ndef a(): ...\n", None),
], ids=["tests", "none", "comment", "by name", "by name, no parentheses", "not cocotb"])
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


WRITTEN = """import cocotb

@cocotb.test()
async def counts(dut):
    ...

@cocotb.test(name="other name")
async def named(dut):
    ...

@cocotb.parametrize(width=[1, 2])
@cocotb.test()
async def table(dut, width):
    ...

class Again:
    @cocotb.test()
    async def inside(self):
        ...

def outer():
    @cocotb.test()
    async def nested():
        ...
"""


@pytest.mark.parametrize("text, found", [
    (WRITTEN, [("counts", 3, False), ("other name", 7, False), ("table", 12, True)]),
    (TESTS, [("counts", 14, False), ("wraps", 22, False)]),
    ("@cocotb.test\ndef a(dut): ...\n", [("a", 1, False)]),
    ("from cocotb import test\n@test()\nasync def a(dut): ...\n", [("a", 2, False)]),
    ("@test()\nasync def a(dut): ...\n", []),
    ("import cocotb\n@cocotb.test(name=NAME)\nasync def a(dut): ...\n", [("a", 2, False)]),
    ("import cocotb\n@cocotb.test()\nasync def a(:\n", []),
], ids=["written", "tests", "no parentheses", "by name", "not cocotb", "name is no string", "does not parse"])
def test_the_tests_a_file_writes_are_read_with_their_line(text, found):
    assert [(each.name, each.line, each.several) for each in written_in(text)] == found


def _printed(**said) -> str:
    """A line of a run, as the helper prints it."""
    return "candide-cocotb: " + json.dumps(said)


SAID = [
    "     0.00ns INFO     cocotb.regression   regression.py:545  in _log_test_start    running test_counter.counts (1/3)",
    "Traceback (most recent call last):",
    '  File "/a chip/checks/test_counter.py", line 27, in counts',
    "    assert int(dut.n.value) == expected",
    "AssertionError: 6 != 5",
    "     0.00ns WARNING  cocotb.regression   regression.py:725  in _record_test_failed   test_counter.counts failed",
    _printed(name="counts", line=15, ok=False, skipped=False, said="6 != 5", until=0.0, seconds=0.25),
    "     0.00ns INFO     cocotb.regression   regression.py:579  in _record_test_skipped   skipping test_counter.later (2/3)",
    _printed(name="later", line=21, ok=True, skipped=True, said="", until=0.0, seconds=0.0),
    "     0.00ns INFO     cocotb.regression   regression.py:545  in _log_test_start    running test_counter.wraps (3/3)",
    "     0.00ns INFO     cocotb.regression   regression.py:560  in _log_test_end   test_counter.wraps passed",
    _printed(name="wraps", line=23, ok=True, skipped=False, said="", until=180.0, seconds=0.5),
]


def test_the_result_of_each_test_is_made_from_the_lines_of_the_run():
    found = results_of("test_counter", "checks/test_counter.py", [], SAID)
    assert [(each.name, each.result, each.duration) for each in found] == [
        ("test_counter::counts", "FAIL", 0.25), ("test_counter::later", "SKIP", 0.0), ("test_counter::wraps", "OK", 0.5),
    ]
    assert (found[0].failed_at, found[0].message) == (("checks/test_counter.py", 26), "6 != 5")
    assert (found[1].failed_at, found[2].failed_at) == (None, None)


def test_one_that_fails_after_others_that_did_not_run_has_its_own_line_and_reason():
    seed = "Test failed with RANDOM_SEED=1798372489"  # all that cocotb 1 notes, and it says why after "failed"
    said = [
        "     0.00ns INFO     cocotb.regression   regression.py:360  in _init_test   skipping later (1/3)",
        "     0.00ns INFO     cocotb.regression   regression.py:559  in _start_test  running second (2/3)",
        "     3.00ns INFO     cocotb.regression   regression.py:480  in _log_test_failed   second failed",
        "                       Traceback (most recent call last):",
        '                         File "/a chip/checks/test_counter.py", line 22, in second',
        '                         File "/a chip/checks/test_counter.py", line 16, in check',
        "                       AssertionError: n is wrong",
        "     3.00ns INFO     cocotb.regression   regression.py:559  in _start_test  running third (3/3)",
        "     6.00ns INFO     cocotb.regression   regression.py:480  in _log_test_failed   third failed",
        '                         File "/a chip/checks/test_counter.py", line 28, in third',
        "                       ValueError: bad",
        _printed(name="later", line=5, ok=True, skipped=True, said="", until=0.0, seconds=0.0),
        _printed(name="second", line=19, ok=False, skipped=False, said=seed, until=3.0, seconds=0.0),
        _printed(name="third", line=25, ok=False, skipped=False, said=seed, until=6.0, seconds=0.0),
    ]
    _later, second, third = results_of("test_counter", "checks/test_counter.py", [], said)
    assert (second.failed_at[1], second.message, third.failed_at[1], third.message) == (15, "n is wrong", 27, "ValueError: bad")
    assert messages(said, "checks/test_counter.py") == [
        "checks/test_counter.py:16:1:@3000ps:(assertion error): second: n is wrong",
        "checks/test_counter.py:28:1:@6000ps:(assertion error): third: ValueError: bad",
    ]


@pytest.mark.parametrize("printed", ["not json", '{"name": 1}', "[]", "[" * 100_000, json.dumps(
    {"name": "x", "line": 1, "ok": True, "skipped": False, "said": "", "until": float("inf"), "seconds": 0.0})])
def test_what_a_test_prints_itself_is_no_result(printed):
    assert len(results_of("test_counter", "checks/test_counter.py", [], [f"candide-cocotb: {printed}", *SAID])) == 3


def test_the_tests_the_run_left_out_are_not_results_of_it():
    found = results_of("test_counter", "checks/test_counter.py", ["test_counter::counts", "test_counter::wraps"], SAID)
    assert [each.name for each in found] == ["test_counter::counts", "test_counter::wraps"]


def test_one_the_user_skips_is_skipped_and_one_cocotb_does_not_know_failed():
    found = results_of("test_counter", "checks/test_counter.py", ["test_counter::later", "test_counter::gone"], SAID)
    assert [(each.name, each.result) for each in found] == [("test_counter::later", "SKIP"), ("test_counter::gone", "FAIL")]


def test_the_cases_of_a_test_asked_by_its_name_are_its_results():
    said = [_printed(name=f"{name}/width=1", line=6, ok=True, skipped=name != "table", said="", until=0.0, seconds=0.0) for name in ("table", "other")]
    found = results_of("test_counter", "checks/test_counter.py", ["test_counter::table"], said)
    assert [(each.name, each.result) for each in found] == [("test_counter::table/width=1", "OK")]


def test_the_tests_asked_for_are_one_regular_expression():
    written = written_in(WRITTEN)
    assert only_of("a/test_counter.py", ["a.test_counter::wraps", "a.test_counter::table"], written) == r"^test_counter\.(?:wraps|table/.*)$"
    assert only_of("a/test_counter.py", ["test_counter::a.b"], written) == r"^test_counter\.(?:a\.b)$"
    assert only_of("a/test_counter.py", [], written) == ""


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
    assert core.commands.run("fpga.tests") == ["test_counter::counts", "test_counter::wraps"]
    assert core.commands.run("fpga.simulated").ok and "reset" in core.commands.run("fpga.waves")


@pytest.mark.parametrize("design", ["counter.sv", "counter.vhd"])
def test_what_failed_is_said_at_its_line_and_its_time(run, design):
    core, result, said = run(design, TESTS.replace("range(12)", "range(11)"))
    assert result.exit_code and result.failed_tests == ("test_counter::wraps",)
    assert said == [("checks/test_counter.py", 27, "wraps: should have wrapped")]  # one fact, not two
    results = core.commands.run("fpga.model").results
    assert [(each.name, each.result) for each in results] == [("test_counter::counts", "OK"), ("test_counter::wraps", "FAIL")]
    assert results[1].failed_at == ("checks/test_counter.py", 26)
    failed = core.commands.run("fpga.simulated").failed_at
    assert failed is not None and failed.count * 10.0**failed.exponent == pytest.approx(180e-9, abs=15e-9)


def test_one_test_runs_alone_and_the_others_result_stays(run):
    core, result, said = run("counter.sv", TESTS.replace("range(12)", "range(11)"))
    assert core.commands.run("fpga.test", names=["test_counter::counts"]).exit_code == 0
    assert [(each.name, each.result) for each in core.commands.run("fpga.model").results] == [
        ("test_counter::counts", "OK"), ("test_counter::wraps", "FAIL"),
    ]
    assert core.commands.run("fpga.test", names=["test_counter"]).exit_code
    with pytest.raises(ValueError, match="no test named test_counter::gone"):
        core.commands.run("fpga.test", names=["test_counter::gone"])


def test_two_files_of_the_same_name_run_their_own_tests(run):
    core, _result, _said = run("counter.sv", TESTS)
    other = core.workspace.root / "others"
    other.mkdir()
    (other / "test_counter.py").write_text(TESTS.replace("range(12)", "range(11)"))
    core = new_core(core.workspace.root)
    assert fpga.activate(core) is not None
    tests = core.commands.run("fpga.tests")
    assert len(tests) == 4 == len(set(tests))
    results = {name: core.commands.run("fpga.test_one", name=name).exit_code for name in tests if name.endswith("::wraps")}
    assert sorted(results.values()) == [0, 1] and results[next(name for name in results if "others" in name)] == 1


def test_the_waves_of_a_test_are_those_of_its_bench(run):
    core, result, said = run("counter.sv", TESTS.replace("range(12)", "range(11)"))
    run_of_it = core.commands.run("fpga.simulated", bench="test_counter::wraps")
    assert run_of_it.bench == "test_counter" and run_of_it.waves.is_file()
    assert "reset" in core.commands.run("fpga.waves", bench="test_counter::wraps")


PARAMETRIZED = """

@cocotb.parametrize(width=[1, 2])
@cocotb.test()
async def table(dut, width):
    await start(dut)
"""


def test_a_parametrized_test_is_its_cases_once_a_run_told_them(run):
    core, result, said = run("counter.sv", TESTS + PARAMETRIZED)
    assert core.commands.run("fpga.tests") == [
        "test_counter::counts", "test_counter::wraps", "test_counter::table/width=1", "test_counter::table/width=2",
    ]
    assert core.commands.run("fpga.test", names=["test_counter::table"]).exit_code == 0  # both, asked by their name
    (core.workspace.root / "checks" / "test_counter.py").write_text(TESTS + PARAMETRIZED.replace("[1, 2]", "[2, 3]"))
    gone = core.commands.run("fpga.test_one", name="test_counter::table/width=1")  # cocotb runs no test, and is content
    assert gone.exit_code and gone.failed_tests == ("test_counter::table/width=1",)
    (core.workspace.root / "checks" / "test_counter.py").write_text(TESTS + PARAMETRIZED)
    source = core.workspace.root / "rtl" / "counter.sv"
    source.write_text(COUNTER.replace("n + 1;", "n + ;"))  # does not compile: the cases are still known
    assert len(core.commands.run("fpga.test", names=["test_counter"]).failed_tests) == 4 == len(core.commands.run("fpga.tests"))
    again = new_core(core.workspace.root)
    assert fpga.activate(again) is not None
    assert again.commands.run("fpga.tests") == ["test_counter::counts", "test_counter::wraps", "test_counter::table"]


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
