"""Proofs of assertions. The words of SymbiYosys and GHDL here are theirs; the real ones, when they are there, are asked too."""

import shutil

import pytest

from candide.core.trust import Trust
from candide.plugins import fpga
from candide.plugins.hdl_project import Bench, read_project
from candide.plugins.hdl_prove import Prover, as_claims, claimers, message, of_the_design, read_verdict, to_read
from candide.plugins.meson_jobs import Finished
from plugins.test_fpga import new_core

COUNTER = """module counter (input logic clk, input logic reset, output logic [3:0] n);
  initial n = 0;
  always_ff @(posedge clk) if (reset || n == 9) n <= 0; else n <= n + 1;
`ifdef FORMAL
  always_ff @(posedge clk) begin
    digit: assert (n < 10);
    full: cover (n == 9);
  end
`endif
endmodule
"""
WRONG = COUNTER.replace("counter", "wrong").replace("n == 9) n <=", "n == 12) n <=").replace("full:", "never: cover (n == 14);\n    full:")
IN_VHDL = """library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;
entity timer is port (clk, start : in std_logic; busy : out std_logic); end entity;
architecture rtl of timer is
  signal n : unsigned(2 downto 0) := (others => '0');
begin
  process (clk) begin
    if rising_edge(clk) then
      if start = '1' then n <= to_unsigned(5, 3); elsif n /= 0 then n <= n - 1; end if;
    end if;
  end process;
  busy <= '1' when n /= 0 else '0';
  -- psl default clock is rising_edge(clk);
  -- psl small : assert always n < LIMIT;
  -- psl begins : assert always start -> next busy;
end architecture;
"""


@pytest.mark.parametrize("path, text, found", [
    ("a.sv", COUNTER, ["counter"]),
    ("a.sv", COUNTER + "module plain (input a);\nendmodule\n", ["counter"]),
    ("a.v", "module a (input clk);\n  // assert (x);\nendmodule\n", []),
    ("a.v", "module a (input clk);\n  initial assert (1);\nendmodule\n", []),
    ("a_tb.sv", "module a_tb;\n  always @(posedge clk) assert (x);\nendmodule\n", []),
    ("a.sv", "module a (input clk);\n  assert property (@(posedge clk) clk);\nendmodule\n", ["a"]),
    ("a.vhd", IN_VHDL, ["timer"]),
    ("a.vhd", IN_VHDL.replace("-- psl small", "small").replace("-- psl begins", "begins"), ["timer"]),
    ("a.vhd", IN_VHDL.replace("-- psl", "-- "), []),
    ("a.vhd", "entity a is port (clk : in bit); end;\narchitecture r of a is begin\n assert true report \"always\";\nend;\n", []),
    ("a.py", "assert (1)", []),
])
def test_a_module_with_ports_that_claims_something_is_to_prove(path, text, found):
    assert claimers(path, text) == found


SAID = """SBY 16:51:23 [run_short] engine_0: smtbmc --keep-going
SBY 16:51:23 [run_short] summary: engine_0 (smtbmc --keep-going) returned FAIL
SBY 16:51:23 [run_short] summary: counterexample trace: run_short/engine_0/trace0.vcd
SBY 16:51:23 [run_short] summary:   failed assertion g.wrong at a b/g.sv:7.5-7.27 step 6
SBY 16:51:23 [run_short] summary: counterexample trace: run_short/engine_0/trace1.vcd
SBY 16:51:23 [run_short] summary:   failed assertion g._witness_.check_g_sv_3_assert_6 at a b/g.sv:8.5-8.25 step 1
SBY 16:51:23 [run_short] summary:   failed assertion g.wrong at a b/g.sv:7.5-7.27 step 8
SBY 16:51:23 [run_short] DONE (FAIL, rc=2)
SBY 16:51:23 [run_reach] summary: cover trace: run_reach/engine_0/trace0.vcd
SBY 16:51:23 [run_reach] summary:   reached cover statement g.can at a b/g.sv:9.5-9.25 step 7
SBY 16:51:23 [run_reach] summary: unreached cover statements:
SBY 16:51:23 [run_reach] summary:   g.cannot at a b/g.sv:10.5-10.29
SBY 16:51:23 [run_reach] DONE (FAIL, rc=2)
SBY 16:51:24 [run_whole] summary: counterexample trace [induction]: run_whole/engine_0/trace_induct.vcd
SBY 16:51:24 [run_whole] summary:   failed assertion g.guess at a b/g.sv:3.75-3.95
SBY 16:51:24 [run_whole] DONE (PASS, rc=0)""".split("\n")


def test_what_is_broken_and_when_is_read():
    verdict = read_verdict(SAID)
    assert [message(claim, 20) for claim in verdict.claims] == [
        "a b/g.sv:7:5:@60ns:(assertion error): 'wrong' is false at step 6",
        "a b/g.sv:8:5:@10ns:(assertion error): this is false at step 1 (a register that is given no first value may have any)",
        "a b/g.sv:9:5:error: 'can' is never reached in 20 steps",
        "a b/g.sv:10:5:error: 'cannot' is never reached in 20 steps",
    ]
    assert [(claim.broken, claim.step, claim.trace.rpartition("/")[2]) for claim in verdict.claims] == [
        (True, 6, "trace0.vcd"), (True, 1, "trace1.vcd"), (False, 7, "trace0.vcd"), (False, None, ""),
    ]
    assert verdict.ends == {"run_short": "FAIL", "run_reach": "FAIL", "run_whole": "PASS"}


FROM_GHDL = """  /*# c.vhd:9:3 */
  assign n30 = ~(* src="c.vhd:9.3" *) n29;
  /*# c.vhd:9:3 */
  (* src="c.vhd:9.3" *) always @*
    if (!n30)
      $fatal(1, "assertion failure small");
  /*# c.vhd:10:3 */
  (* src="c.vhd:10.3" *) always @*
    if (!n51)
      $fatal(1, "assertion(cover) failure next_one_cover");
  /*# c.vhd:11:3 */
  seen: assert n59 = '1' severity note; --  cover
  /*# c.vhd:12:3 */
  n42: assert n41 = '1' severity warning; --  assume"""


def test_ghdls_assertions_become_yosys_ones_with_their_places():
    text, places = as_claims(FROM_GHDL)
    lines = text.split("\n")
    assert len(lines) == len(FROM_GHDL.split("\n"))
    assert {lines[line - 1].strip(): place for line, place in places.items()} == {
        "always @* begin claim_small: assert (n30); end": ("c.vhd", 9, 3),
        "always @* begin claim_waited_next_one: cover (n51); end": ("c.vhd", 10, 3),
        "always @* begin claim_seen: cover (n59); end": ("c.vhd", 11, 3),
        "always @* begin claim_n42: assume (n41); end": ("c.vhd", 12, 3),
    }
    assert "$fatal" not in text and "if (!" not in text


FROM_GHDL_7 = """  /*# c.vhd:16:10 */
  (* src="c.vhd:16.10" *) always @(posedge clk)
    if (!n45)
      $fatal(1, "assertion failure begins");
  /*# c.vhd:17:10 */
  (* src="c.vhd:17.10" *) always @(posedge clk)
    if (n46)
      $info("assertion(cover) begins_cover");"""


def test_ghdls_newer_assertions_keep_their_clock():
    text, places = as_claims(FROM_GHDL_7)
    lines = text.split("\n")
    assert {lines[line - 1].strip(): place for line, place in places.items()} == {
        "always @(posedge clk) begin claim_begins: assert (n45); end": ("c.vhd", 16, 10),
        "always @(posedge clk) begin claim_waited_begins: cover (n46); end": ("c.vhd", 17, 10),
    }


def test_the_waves_are_of_the_design_alone():
    header = "$var integer 32 t smt_step $end\n$var event 1 ! smt_clock $end\n"
    rest = "$scope module g $end\n$var wire 1 n0 a $end\n$upscope $end\n$enddefinitions $end\n#0\n"
    assert of_the_design(f"{header}{rest}1!\nb0001 t\nb1 n0\n") == f"{rest}b1 n0\n"


def test_the_depth_is_said_in_the_project_file(tmp_path):
    (tmp_path / "fpga.toml").write_text('top = "a"\nsources = ["*.sv"]\nproof_steps = 50\n')
    assert read_project(tmp_path).proof_steps == 50


BENCH = "module debounce_tb;\n  reg clk = 0;\n  initial begin\n    @(posedge clk);\n    $finish;\n  end\nendmodule\n"


def test_a_proof_reads_no_test_bench(tmp_path):
    texts = {"rtl/debounce.v": COUNTER, "rtl/late_tb.v": BENCH, "tests/debounce_tb.v": BENCH, "tests/model.v": COUNTER}
    for path, text in texts.items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text)
    read = lambda path: path.read_text()
    sources, tests = ["rtl/debounce.v", "rtl/late_tb.v", "tests/debounce_tb.v"], ["tests/debounce_tb.v", "tests/model.v"]
    assert to_read(tmp_path, "rtl/debounce.v", sources, tests, read) == ["rtl/debounce.v"]
    assert to_read(tmp_path, "tests/model.v", sources, tests, read) == ["rtl/debounce.v", "tests/model.v"]


@pytest.mark.parametrize("by_slang, by_yosys, said", [
    ("a.v:46:3: error: reading net state during design initialization unsupported", "b.v:30: ERROR: syntax error, unexpected '@'", ["a.v:46", "b.v:30"]),
    ("a.v:46:3: error: reading net state during design initialization unsupported", "a.v:50: ERROR: syntax error", ["a.v:46", "a.v:50"]),
    ("a.v:5:3: error: expected ';'", "a.v:6: ERROR: syntax error", ["a.v:5"]),
])
def test_what_each_reader_refuses_is_said_once(tmp_path, by_slang, by_yosys, said):
    def run(argv, _cwd):
        return Finished(1, False, 0.1, (by_slang if "read_slang" in argv[-1] else by_yosys,))

    prover = Prover(tmp_path, run, lambda name: name, lambda path: "")
    proved = prover.prove(Bench("prove a", "a.v", 0, "a", proof=True), ["a.v"], 5)
    assert [":".join(line.split(":")[:2]) for line in proved.finished.lines] == said and proved.finished.exit_code


# The real tools


@pytest.fixture
def prove(tmp_path):
    if not all(map(shutil.which, ("sby", "yosys", "ghdl"))):
        pytest.skip("SymbiYosys is not on the PATH")
    root = tmp_path / "a chip"
    (root / "rtl").mkdir(parents=True)
    Trust().trust(root)

    def run(**files):
        for name, text in files.items():
            (root / "rtl" / name.replace("_", ".")).write_text(text)
        core = new_core(root)
        assert fpga.activate(core) is not None
        result = core.commands.run("fpga.prove")
        said = [(fact.location.path, fact.location.range.start.line + 1, fact.message) for fact in core.facts.all("diagnostic") if fact.source != "hdl"]
        return core, result, sorted(said, key=lambda each: each[1])

    return run


def test_what_is_always_true_is_proved(prove):
    core, result, said = prove(counter_sv=COUNTER)
    assert (result.exit_code, result.errors, said) == (0, 0, [])
    run = core.commands.run("fpga.simulated")
    assert run.ok and run.note == "A way to reach 'full'" and "n" in core.commands.run("fpga.waves")
    assert core.commands.run("fpga.tests") == ["prove counter"]


def test_what_is_broken_comes_with_its_waves(prove):
    core, result, said = prove(wrong_sv=WRONG)
    assert result.exit_code and result.failed_tests
    assert said == [("rtl/wrong.sv", 6, "'digit' is false at step 11"), ("rtl/wrong.sv", 7, "'never' is never reached in 20 steps")]
    assert [run.title for run in core.commands.run("fpga.simulations")] == ["prove wrong", "prove wrong: 1 breaks digit", "prove wrong: 2 reaches full"]
    run = core.commands.run("fpga.simulated")
    assert (run.failed_at.count, run.note) == (110, "The shortest way to make 'digit' false")


def test_assertions_in_vhdl(prove):
    core, result, said = prove(timer_vhd=IN_VHDL.replace("LIMIT", "6"))
    assert (result.exit_code, said) == (0, [])
    core, result, said = prove(timer_vhd=IN_VHDL.replace("LIMIT", "5"))
    assert [(path, line) for path, line, _message in said] == [("rtl/timer.vhd", 15)]
    assert "'small' is false at step" in said[0][2]


def test_a_property_the_free_tools_do_not_read_says_what_to_write(prove):
    _core, result, said = prove(a_sv="module a (input clk, x, output reg y);\n  always @(posedge clk) y <= x;\n  assert property (@(posedge clk) x |=> y);\nendmodule\n")
    assert result.exit_code and said[0][:2] == ("rtl/a.sv", 3) and "$past(a)" in said[0][2]


def test_the_projects_own_file_is_asked_as_it_is(prove, tmp_path):
    (tmp_path / "a chip" / "wrong.sby").write_text(
        "[tasks]\none\ntwo\n[options]\nmode bmc\ndepth 15\n[engines]\nsmtbmc\n[script]\nread -formal wrong.sv\nprep -top wrong\n[files]\nrtl/wrong.sv\n"
    )
    core, result, said = prove(wrong_sv=WRONG)
    assert core.commands.run("fpga.tests") == ["prove wrong.sby"]
    assert result.exit_code and said == [("rtl/wrong.sv", 6, "'digit' is false at step 11")]
    assert core.commands.run("fpga.simulated").waves.is_file()
    assert not (tmp_path / "a chip" / "wrong_one").exists()


def test_a_bench_in_verilog_listed_in_the_project_stops_no_proof(prove, tmp_path):
    chip = tmp_path / "a chip"
    (chip / "tests").mkdir()
    (chip / "tests" / "debounce_tb.v").write_text(BENCH)
    (chip / "fpga.toml").write_text('top = "debounce"\nsources = ["rtl/*.v"]\ntests = ["tests/*.v"]\n')
    design = "module debounce (input clk, input rst, output reg q);\n  always @(posedge clk) q <= !rst;\n`ifdef FORMAL\n  initial assume (rst);\n" \
        "  reg seen = 0;\n  always @(posedge clk) begin\n    seen <= 1;\n    if (seen && $past(rst)) off: assert (!q);\n  end\n`endif\nendmodule\n"
    core = _with(chip, design)
    result = core.commands.run("fpga.prove")
    assert (result.exit_code, [fact.message for fact in core.facts.all("diagnostic") if fact.source != "hdl"]) == (0, [])


def _with(chip, design):
    (chip / "rtl" / "debounce.v").write_text(design)
    core = new_core(chip)
    assert fpga.activate(core) is not None
    return core
