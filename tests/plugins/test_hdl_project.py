import os

import pytest

from candide.plugins.hdl_messages import Moment, read_messages
from candide.plugins.hdl_project import VHDL_RULES, Bench, ProjectError, benches, files_of, read_project
from candide.plugins.hdl_simulation import programs, simulation

VHDL_BENCH = """-- entity commented is end entity;
library ieee;
entity Counter_TB is
  -- port of nothing
end entity;
entity helper is
  port (a : in bit);
end entity;
"""
VERILOG_BENCH = """`timescale 1ns / 1ps
// module commented;
module counter_tb;
endmodule
module other_tb #(parameter W = 4) ();
endmodule
module helper(input a);
endmodule
"""


def _project(tmp_path, text='top = "counter"\nsources = ["src/*.vhd", "src/*.v"]\ntests = ["test/*"]\n', **files):
    (tmp_path / "fpga.toml").write_text(text)
    for path, content in {"src/counter.vhd": "", "test/a.vhd": VHDL_BENCH, "test/b.v": VERILOG_BENCH, **files}.items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(content)
    return tmp_path


def _read(path):
    return path.read_text()


def test_the_benches_are_the_modules_without_a_port(tmp_path):
    root = _project(tmp_path)
    assert benches(root, read_project(root), _read) == [
        Bench("counter_tb", "test/a.vhd", 2), Bench("counter_tb", "test/b.v", 2), Bench("other_tb", "test/b.v", 4),
    ]


@pytest.mark.parametrize("text", [
    'sources = ["a.v"]', "top = 3", 'top = "a b"', 'top = "$(rm)"', 'top = "a"\nplatform = "os; rm"', "not toml", 'top = "a"\ncommand = "ls"', 'top = "a"\nsources = "x"',
    'top = "a"\nsources = ["../secret.v"]', 'top = "a"\nsources = ["/etc/x.v"]', 'top = "a"\nsources = [3]',
    'top = "a"\nstop = "soon"', 'top = "a"\nstop = "1 ms; $system"',
])
def test_a_file_that_makes_no_sense_is_refused_with_a_reason(tmp_path, text):
    with pytest.raises(ProjectError, match="fpga.toml"):
        read_project(_project(tmp_path, text))


@pytest.mark.skipif(os.name == "nt", reason="links need rights there")
def test_a_link_out_of_the_project_is_left_out(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    _project(root)
    (tmp_path / "secret.v").write_text("")
    (root / "src/link.v").symlink_to(tmp_path / "secret.v")
    (root / "src/notes.txt").write_text("")
    assert files_of(root, ("src/*",)) == ["src/counter.vhd"]


def test_a_file_that_looks_like_an_option_does_not_pass_for_one(tmp_path):
    root = _project(tmp_path, **{"-o.v": ""})
    assert files_of(root, ("*.v",)) == ["./-o.v"]


def test_a_vhdl_bench_is_run_by_ghdl_with_the_vhdl_files(tmp_path):
    made = simulation(tmp_path, Bench("tb", "test/tb.vhd", 0), ["src/a.vhd", "src/b.v", "test/tb.vhd"], "2 us", str, lambda _path: "")
    assert programs(Bench("tb", "test/tb.vhd", 0)) == ("ghdl",)
    assert (*made.compiled, made.run) == (
        ("ghdl", "-i", *VHDL_RULES, "--workdir=build/sim/tb", "src/a.vhd", "test/tb.vhd"),
        ("ghdl", "-m", *VHDL_RULES, "--workdir=build/sim/tb", "-o", "build/sim/tb/tb", "tb"),
        ("ghdl", "--elab-run", *VHDL_RULES, "--workdir=build/sim/tb", "-o", "build/sim/tb/tb", "tb",
         "--vcd=build/sim/tb/tb.vcd", "--vcd-enums", "--stop-time=2us"),
    )


def test_a_verilog_bench_is_run_by_icarus_and_writes_its_waves(tmp_path):
    made = simulation(tmp_path, Bench("tb", "test/tb.v", 0), ["src/a.vhd", "src/b.v", "test/tb.v"], "2 us", str, lambda _path: "")
    (compile,), run = made.compiled, made.run
    assert compile[-4:] == ("build/sim/tb/tb.vvp", "build/sim/tb/candide_waves.v", "src/b.v", "test/tb.v")
    assert ("-s", "tb", "-s", "candide_waves") == compile[compile.index("-s") :][:4]
    assert {"-Isrc", "-Itest"} <= set(compile)
    assert run == ("vvp", "-n", "build/sim/tb/tb.vvp")
    (path, text), = made.writes
    assert path == "build/sim/tb/candide_waves.v"
    assert '$dumpfile("build/sim/tb/tb.vcd")' in text and "$dumpvars(0, tb)" in text and "#2000000 " in text


def _said(tmp_path, *lines):
    said = read_messages(lines, tmp_path)
    return said, [(f.location.path, f.location.range.start.line, f.location.range.start.character, f.data["severity"], f.message) for f in said.facts]


def test_an_error_that_goes_on_in_the_next_line_is_one(tmp_path):
    _whole, facts = _said(tmp_path, "x.vhd:2:16:error: ';' expected at end of signal assignment", "x.vhd:2:16:error: (found: ':')", "x.vhd:4:1:error: other")
    assert [fact[-1] for fact in facts] == ["';' expected at end of signal assignment (found: ':')", "other"]


def test_what_ghdl_says_in_two_messages_is_one_problem(tmp_path):
    _whole, facts = _said(
        tmp_path, 'rcc.vhd:31:5:warning: instance "u_osc" of component "SB_HFOSC" is not bound [-Wbinding]', "    u_osc: SB_HFOSC", "    ^",
        "rcc.vhd:16:14:warning: (in default configuration of rcc(interieur))",
        'rx.vhd:152:1:error: for default port binding of component instance "CTRL0":', "CTRL0 : ADC_CTRL", "^",
        'rx.vhd:152:1:error: signal interface "clk" has no association in entity "ADC_CTRL"', 'rx.vhd:152:1:error: signal interface "rst" has no association in entity "ADC_CTRL"',
        'rx.vhd:160:1:error: for default port binding of component instance "CTRL1":',
    )
    assert [(row, message) for _path, row, _column, _severity, message in facts] == [
        (30, 'instance "u_osc" of component "SB_HFOSC" is not bound: the project has no entity of that name. A block of the chip is known when the design is built, '
             "and does nothing in a simulation"),
        (151, 'signal interface "clk" has no association in entity "ADC_CTRL", for component instance "CTRL0"'),
        (151, 'signal interface "rst" has no association in entity "ADC_CTRL", for component instance "CTRL0"'),
        (159, 'for default port binding of component instance "CTRL1":'),
    ]


def test_ghdl_errors_have_their_place(tmp_path):
    said, facts = _said(
        tmp_path, 'src/x.vhd:12:16:error: no declaration for "x"', "  led <= x;", "         ^",
        "src/x.vhd:3:1:warning: unit is not used [-Wunused]", "/opt/suite/libexec/ghdl:error: cannot find entity tip",
    )
    assert facts == [("src/x.vhd", 11, 15, "error", 'no declaration for "x"'), ("src/x.vhd", 2, 0, "warning", "unit is not used")]
    assert said.placeless == ("cannot find entity tip",)
    assert said.failed_at is None


def test_a_column_after_a_tab_is_the_editors(tmp_path):
    (tmp_path / "x.vhd").write_text("\n\tcount <= vlue;\n", encoding="utf-8")
    _all, facts = _said(tmp_path, 'x.vhd:2:18:error: no declaration for "vlue"')
    assert facts[0][:3] == ("x.vhd", 1, 10)


def test_a_failed_assertion_says_when(tmp_path):
    said, facts = _said(
        tmp_path, "test/tb.vhd:20:5:@10ns:(report note): starting", "test/tb.vhd:24:5:@70ns:(assertion error): expected 6, got 5",
        "test/tb.vhd:25:5:@80ns:(assertion failure): worse",
    )
    assert facts[0] == ("test/tb.vhd", 23, 4, "error", "expected 6, got 5")
    assert len(facts) == 2
    assert said.failed_at == Moment(70, -9)
    assert said.failed_at.in_units_of(-15) == 70_000_000


def test_icarus_errors_have_their_place(tmp_path):
    said, facts = _said(
        tmp_path, "src/bad.v:1: syntax error", "I give up.", "src/b.v:4: error: Unknown module type: y", "src/b.v:5: warning: implicit wire",
        "ERROR: test/tb.v:13: expected 6, got 5", "       Time: 70000  Scope: tb", "INFO: test/tb.v:14: fine", "FATAL: test/tb.v:15: stop",
        "       Time: 80000  Scope: tb", 'error: Unable to find the root module "z" in the Verilog source.',
    )
    assert facts == [
        ("src/bad.v", 0, 0, "error", "syntax error"), ("src/b.v", 3, 0, "error", "Unknown module type: y"),
        ("src/b.v", 4, 0, "warning", "implicit wire"), ("test/tb.v", 12, 0, "error", "expected 6, got 5"),
        ("test/tb.v", 14, 0, "error", "stop"),
    ]
    assert said.placeless == ('Unable to find the root module "z" in the Verilog source.',)


def test_the_time_of_a_failure_in_icarus_is_in_the_unit_of_its_waves(tmp_path):
    said, _facts = _said(tmp_path, "ERROR: test/tb.v:13: no", "       Time: 70000  Scope: tb")
    assert said.failed_at == Moment(70_000)
    assert said.failed_at.in_units_of(-12) == 70_000


@pytest.mark.parametrize(
    ("line", "place"),
    [
        ("src/e.v:3: ERROR: syntax error, unexpected ';'", ("src/e.v", 2, "error", "syntax error, unexpected ';'")),
        ("src/e.v:4: Warning: Identifier `\\x' is implicitly declared.", ("src/e.v", 3, "warning", "Identifier `\\x' is implicitly declared.")),
        ("Warning: wire '\\a' is assigned in a block at src/e.v:2.13-2.21.", ("src/e.v", 1, "warning", "wire '\\a' is assigned in a block")),
        ("Warning: Replacing memory \\m with list of registers. See src/e.v:2", ("src/e.v", 1, "warning", "Replacing memory \\m with list of registers")),
        ("Warning: Limited support for tri-state logic. (src/e.v:3)", ("src/e.v", 2, "warning", "Limited support for tri-state logic")),
        ("ERROR: Unknown pin 'IO_X' in line 2.", ("pins/it", 1, "error", "Unknown pin 'IO_X' in line 2.")),
        ("ERROR: Unconstrained IO:led_OBUF_O", ("pins/it", 0, "error", "Unconstrained IO:led_OBUF_O")),
        ("ERROR: Pin 999 not found (pin# style)", ("pins/it", 2, "error", "Pin 999 not found (pin# style)")),
        ("ERROR: IO pin 'led$tr_io' constrained to pin 'Z9', which", ("pins/it", 1, "error", "IO pin 'led$tr_io' constrained to pin 'Z9', which")),
        ("ERROR: IO 'led' is unconstrained in LPF", ("pins/it", 0, "error", "IO 'led' is unconstrained in LPF")),
    ],
)
def test_what_yosys_and_nextpnr_say_has_its_place(tmp_path, line, place):
    (tmp_path / "pins").mkdir()
    (tmp_path / "pins/it").write_text('LOCATE "clk" G2\nLOCATE "led" Z9\nIO_LOC "x" 999;\n')
    (fact,) = read_messages([line], tmp_path, "pins/it").facts
    at = fact.location
    assert (at.path, at.range.start.line, fact.data["severity"], fact.message) == place


def test_an_error_without_a_place_counts_and_a_warning_does_not(tmp_path):
    said = read_messages(["ERROR: Module `\\x' is not part of the design.", "ghdl:warning: old", "Warning: nothing"], tmp_path)
    assert (said.facts, said.placeless) == ((), ("Module `\\x' is not part of the design.",))


def test_slang_and_verilator_say_what_is_wrong_and_what_to_do(tmp_path):
    (tmp_path / "x.v").write_text("\n\tcount = 1\n")
    said, facts = _said(
        tmp_path, "x.v:2:11: error: expected ';'", "x.v:2:2: warning: implicit conversion truncates from 8 to 4 bits [-Wwidth-trunc]",
        "%Warning-BLKSEQ: x.v:2:8: Blocking assignment '=' in sequential logic process", "%Warning-DECLFILENAME: x.v:1:8: Filename 'x' does not match",
        "Build failed: 1 error, 1 warning",
    )
    assert facts == [
        ("x.v", 1, 10, "error", "expected ';'"),
        ("x.v", 1, 1, "warning", "implicit conversion truncates from 8 to 4 bits"),
        ("x.v", 1, 7, "warning", "Blocking assignment '=' in sequential logic process: the lines after it already read the new value: a register is written with <="),
    ]
    assert not any(fact.data["ran"] for fact in said.facts)


def test_the_clock_to_reach_and_the_freed_pins_are_said_in_the_file(tmp_path):
    (tmp_path / "fpga.toml").write_text('clock = 48\nfree_pins = ["mspi"]\n')
    project = read_project(tmp_path)
    assert (project.clock, project.free_pins) == (48, ("mspi",))
    (tmp_path / "fpga.toml").write_text("")
    assert (read_project(tmp_path).clock, read_project(tmp_path).free_pins) == (0, None)


@pytest.mark.parametrize("line", ["clock = 0", 'clock = "48 MHz"', "clock = nan", 'free_pins = ["flash"]', "free_pins = [[]]"])
def test_a_clock_or_a_pin_that_is_none_is_refused(tmp_path, line):
    (tmp_path / "fpga.toml").write_text(line)
    with pytest.raises(ProjectError):
        read_project(tmp_path)
