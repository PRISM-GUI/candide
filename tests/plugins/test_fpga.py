import os

import pytest

from candide.core.code_model import CodeModel
from candide.core.commands import Commands
from candide.core.core import Core
from candide.core.documents import Documents
from candide.core.facts import Facts
from candide.core.languages import Languages
from candide.core.panels import Panels
from candide.core.trust import Trust
from candide.core.workspace import Workspace
from candide.plugins import fpga
from conftest import write_program

BENCH = "entity counter_tb is\nend entity;\n"
OTHER = "entity other_tb is\nend entity;\n"
WAVES = """$timescale 1 fs $end
$scope module counter_tb $end
$var reg 1 ! clk $end
$var reg 4 $ count[3:0] $end
$scope module dut $end
$var reg 1 ! clk $end
$var string 8 * state $end
$upscope $end
$upscope $end
$enddefinitions $end
#0
0!
b0000 $
sidle *
#5000000
1!
b0101 $
scounting *
#80000000
0!
"""
# Says what it is asked to in `said`, for the step it is at; writes waves as it runs.
GHDL = f"""
import pathlib, sys
step = sys.argv[1]
with open("asked", "a") as asked:
    print(*sys.argv[1:], file=asked)
if step == "--elab-run":
    waves = next(each for each in sys.argv if each.startswith("--vcd="))[6:]
    pathlib.Path(waves).write_text({WAVES!r})
said = pathlib.Path("said" + step.replace("-", "_"))
if said.exists():
    print(said.read_text())
    sys.exit(1 if ":error:" in said.read_text() else 0)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "ghdl", GHDL)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "test").mkdir()
    (root / "src/counter.vhd").write_text("")
    (root / "test/counter_tb.vhd").write_text(BENCH)
    (root / "fpga.toml").write_text('top = "counter"\nsources = ["src/*.vhd"]\ntests = ["test/*.vhd"]\n')
    Trust().trust(root)
    return root


def new_core(root):
    workspace, languages = Workspace(root), Languages.load_builtin()
    documents = Documents(languages, workspace=workspace)
    return Core(workspace, documents, CodeModel(documents), Facts(None), Panels(), Commands(), languages)


def _core(root):
    core = new_core(root)
    assert fpga.activate(core) is not None
    return core


def _steps(project):
    """What GHDL was asked, but for the check as the project opens."""
    return [line.split()[0] for line in (project / "asked").read_text().splitlines() if "candide-hdl-" not in line]


def test_a_folder_built_by_another_system_is_left_alone_unless_it_says_what_its_design_is(tmp_path):
    assert not fpga.activate.wanted(new_core(tmp_path))
    (tmp_path / "meson.build").write_text("")
    (tmp_path / "counter.v").write_text("module counter(input clk);\nendmodule\n")
    assert not fpga.activate.wanted(new_core(tmp_path))
    (tmp_path / "fpga.toml").write_text('top = "a"')
    assert fpga.activate.wanted(new_core(tmp_path))


def test_a_test_bench_that_passes_is_a_test_that_passes(project):
    core = _core(project)
    result = core.commands.run("fpga.simulate")
    assert (result.exit_code, result.failed_tests) == (0, ())
    model = core.commands.run("fpga.model")
    assert [(test.name, test.path) for test in model.tests] == [("counter_tb", "test/counter_tb.vhd")]
    assert [result.result for result in model.results] == ["OK"]
    assert _steps(project) == ["-i", "-m", "--elab-run"]
    assert (project / "build/sim/CACHEDIR.TAG").is_file()


def test_a_failed_test_bench_goes_to_problems_and_says_when(project):
    (project / "said__elab_run").write_text("test/counter_tb.vhd:2:5:@70ns:(assertion error): expected 6, got 5")
    core = _core(project)
    result = core.commands.run("fpga.test")
    assert (result.exit_code, result.errors, result.failed_tests) == (1, 1, ("counter_tb",))
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line, fact.message) == ("test/counter_tb.vhd", 1, "expected 6, got 5")
    run = core.commands.run("fpga.simulated")
    assert not run.ok and run.waves == project / "build/sim/counter_tb/counter_tb.vcd"
    assert run.failed_at.in_units_of(-15) == 70_000_000
    (project / "said__elab_run").unlink()
    assert core.commands.run("fpga.simulate").exit_code == 0
    assert core.facts.all("diagnostic") == []


def test_what_does_not_compile_is_not_run(project):
    (project / "said_m").write_text('src/counter.vhd:3:4:error: no declaration for "x"')
    core = _core(project)
    result = core.commands.run("fpga.simulate")
    assert (result.exit_code, result.errors) == (1, 1)
    assert "--elab-run" not in (project / "asked").read_text()


def test_build_compiles_every_bench_and_runs_none(project):
    (project / "test/other_tb.vhd").write_text(OTHER)
    result = _core(project).commands.run("fpga.build")
    assert result.exit_code == 0
    assert _steps(project) == ["-i", "-m"] * 2


def test_simulate_again_takes_the_last_one(project):
    (project / "test/other_tb.vhd").write_text(OTHER)
    core = _core(project)
    core.commands.run("fpga.simulate", bench="other_tb")
    core.commands.run("fpga.simulate")
    assert core.commands.run("fpga.simulated").bench == "other_tb"
    assert core.commands.run("fpga.simulated", bench="counter_tb") is None
    with pytest.raises(ValueError, match="no test bench named x"):
        core.commands.run("fpga.simulate", bench="x")


def test_nothing_runs_in_a_folder_that_is_not_trusted(project):
    Trust().distrust(project)
    core = _core(project)
    for command in ("fpga.simulate", "fpga.build", "fpga.test"):
        with pytest.raises(ValueError, match="trust"):
            core.commands.run(command)
    assert not (project / "asked").exists()


def test_a_simulator_in_the_project_is_not_used(project, monkeypatch):
    write_program(project, "ghdl", GHDL)
    monkeypatch.setenv("PATH", str(project))
    with pytest.raises(ValueError, match="ghdl is not installed"):
        _core(project).commands.run("fpga.simulate")


def test_the_shared_copy_is_used_when_the_path_has_none(project, monkeypatch, tmp_path):
    from candide.core.fpga_tools import suite_dir

    (suite_dir() / "bin").mkdir(parents=True)
    write_program(suite_dir() / "bin", "ghdl", GHDL)
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    assert _core(project).commands.run("fpga.simulate").exit_code == 0


def test_an_agent_reads_the_waves_as_text(project):
    (project / "said__elab_run").write_text("test/counter_tb.vhd:2:5:@70ns:(assertion error): expected 6, got 5")
    core = _core(project)
    with pytest.raises(ValueError, match="nothing was simulated"):
        core.commands.run("fpga.waves")
    core.commands.run("fpga.simulate")
    text = core.commands.run("fpga.waves")
    assert "failed at 70 ns" in text
    assert "Not shown: counter_tb.dut.clk." in text  # the same wire as counter_tb.clk
    count = next(line for line in text.splitlines() if line.startswith("count"))
    assert count.split()[1] == "5" and "│0" in count and "│5" in count
    part = core.commands.run("fpga.waves", signals=["state"], first="4 ns", last="6 ns")
    assert "From 4 ns to 6 ns of 80 ns." in part and "idle" in part and "clk " not in part
    assert "From 4 ns to 80 ns of 80 ns." in core.commands.run("fpga.waves", first="4 ns", last="200 ns")
    for wrong in ({"signals": ["nope"]}, {"first": "soon"}, {"first": "90 ns"}, {"first": "6 ns", "last": "4 ns"}):
        with pytest.raises(ValueError):
            core.commands.run("fpga.waves", **wrong)


def says_from_now_on(project, waves):
    """The simulator writes these waves from now on."""
    write_program(project.parent / "bin", "ghdl", GHDL.replace(repr(WAVES), repr(waves)))


def test_the_waves_of_the_run_before_are_kept_and_compared(project):
    core = _core(project)
    core.commands.run("fpga.simulate")
    assert [run.title for run in core.commands.run("fpga.simulations")] == ["counter_tb"]
    says_from_now_on(project, WAVES.replace("b0101 $", "b0110 $"))
    core.commands.run("fpga.simulate")
    now, before = core.commands.run("fpga.simulations")
    assert (now.title, before.title) == ("counter_tb", "counter_tb, the run before")
    assert "b0110" in now.waves.read_text() and "b0101" in before.waves.read_text()
    text = core.commands.run("fpga.waves", against=before.title)
    assert "1 of 4 signals differ, first counter_tb.count at 5 ns." in text
    count, below, marks = text.splitlines()[-3:]
    assert count.startswith("count") and "│6" in count and "│5" in below and "!" in marks
    assert "all 4 signals are the same up to 80 ns" in core.commands.run("fpga.waves", against="build/sim/counter_tb/counter_tb.vcd")
    with pytest.raises(ValueError):
        core.commands.run("fpga.waves", against="../counter_tb.vcd")


def test_a_run_without_waves_leaves_those_there_were(project):
    core = _core(project)
    core.commands.run("fpga.simulate")
    core.commands.run("fpga.simulate")
    (project / "said_m").write_text('src/counter.vhd:3:4:error: no declaration for "x"')
    core.commands.run("fpga.simulate")
    assert [run.waves.is_file() for run in core.commands.run("fpga.simulations")] == [True, True]


def test_the_run_before_may_be_of_the_last_time_candide_was_open(project):
    _core(project).commands.run("fpga.simulate")
    core = _core(project)
    core.commands.run("fpga.simulate")
    assert core.commands.run("fpga.simulations")[1].title == "counter_tb, the run before"


def test_an_agent_reads_the_waves_of_a_file(project):
    (project / "made.vcd").write_text(WAVES.replace("counter_tb", "elsewhere"))
    core = _core(project)
    assert "From 4 ns to 6 ns" in core.commands.run("fpga.waves", file="made.vcd", signals=["elsewhere.count"], first="4 ns", last="6 ns")
    for wrong in ("../made.vcd", "/etc/passwd", "counter.vhd", "gone.vcd"):
        with pytest.raises(ValueError):
            core.commands.run("fpga.waves", file=wrong)


def test_waves_are_read_in_any_project_and_an_fst_file_asks_for_its_converter(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    monkeypatch.setattr(fpga.fpga_tools, "suite_dir", lambda: tmp_path / "suite")
    root = tmp_path / "project"
    root.mkdir()
    (root / "meson.build").write_text("project('a')\n")
    (root / "made.vcd").write_text(WAVES)
    core = new_core(root)
    fpga.activate(core)
    assert "count" in core.commands.run("fpga.waves", file="made.vcd")
    assert [info.name for info in core.commands.list() if info.name.startswith("fpga.")] == ["fpga.waves", "fpga.where", "fpga.value_names"]
    assert [check for looks in core.tool_checks for check in looks()] == []
    (root / "made.fst").write_bytes(b"")
    core = new_core(root)
    fpga.activate(core)
    (check,) = [check for looks in core.tool_checks for check in looks()]
    assert check.title == "fst2vcd" and check.missing and not check.needed and "made.fst" in check.why


def test_the_code_of_a_signal_is_found_in_any_project_that_has_it(tmp_path):
    (tmp_path / "meson.build").write_text("project('a')\n")
    (tmp_path / "subprojects").mkdir()
    (tmp_path / "subprojects/other.v").write_text("module dut;\n  reg count;\nendmodule\n")
    (tmp_path / "counter.v").write_text("module dut;\n  reg clk;\n  reg count;\nendmodule\n")
    (tmp_path / "tool.py").write_text("class Table:\n    count = 3\n")
    core = new_core(tmp_path)
    fpga.activate(core)
    (place,) = core.commands.run("fpga.where", signal="tb.dut.count")
    assert (place.path, place.line, place.module) == ("counter.v", 2, "dut")


@pytest.mark.skipif(os.name == "nt", reason="links need a right of their own there")
@pytest.mark.parametrize("is_fpga", [False, True])
def test_a_link_or_a_huge_file_is_not_read_for_the_code_of_a_signal(tmp_path, monkeypatch, is_fpga):
    root, outside = tmp_path / "project", tmp_path / "secret.v"
    root.mkdir()
    (root / ("fpga.toml" if is_fpga else "meson.build")).write_text('top = "dut"\nsources = ["*.v"]\n' if is_fpga else "project('a')\n")
    module = "module dut;\n  reg count;\nendmodule\n"
    outside.write_text(module)
    (root / "linked.v").symlink_to(outside)
    core = new_core(root)
    fpga.activate(core)
    assert core.commands.run("fpga.where", signal="dut.count") == []
    (root / "own.v").write_bytes(b"// \xe9\n" + module.encode())
    core.workspace._listed = None
    assert [place.path for place in core.commands.run("fpga.where", signal="dut.count")] == ["own.v"]
    monkeypatch.setattr(fpga, "_MOST_SOURCE_BYTES", 10)
    assert core.commands.run("fpga.where", signal="dut.count") == []


def test_reading_is_free_and_running_asks(project):
    asks = {info.name: info.mutating for info in _core(project).commands.list() if info.name.startswith("fpga.")}
    assert {name for name, mutating in asks.items() if mutating} == {
        "fpga.build", "fpga.read_design", "fpga.test", "fpga.test_one", "fpga.simulate", "fpga.load", "fpga.write_flash", "fpga.new_bench", "fpga.prove", "fpga.use_board",
    }


def test_a_project_file_that_cannot_be_read_is_said_not_raised(project):
    core = _core(project)
    said = []
    core.observe_status(lambda *_: said.append(_))
    (project / "fpga.toml").write_text("top = 3")
    assert core.commands.run("fpga.model").tests == ()
    assert "top is a text" in str(said)


def test_the_simulator_a_project_needs_is_among_its_tools(project, monkeypatch, tmp_path):
    from candide.core.setup import FpgaTools

    core = _core(project)
    (looks,) = core.tool_checks
    assert [(check.title, check.missing, check.needed) for check in looks()][:1] == [("GHDL", False, True)]
    monkeypatch.setenv("PATH", str(tmp_path / "none"))
    monkeypatch.setattr(fpga.fpga_tools, "has_release", lambda: True)
    monkeypatch.setattr(fpga.sys, "platform", "linux")
    (project / "test/other.v").write_text("module other_tb;\nendmodule\n")
    (project / "fpga.toml").write_text('top = "counter"\ntests = ["test/*"]\n')
    assert [(check.title, check.missing, check.fix) for check in looks()] == [("GHDL", True, FpgaTools()), ("Icarus Verilog", True, FpgaTools()), ("Yosys", True, FpgaTools())]
    assert not looks()[-1].needed


@pytest.mark.parametrize("toml", ["", 'top = "a"\nsources = ["src/*.sv"]\n'])
def test_the_names_of_values_come_from_a_package_and_an_included_file(tmp_path, toml):
    (tmp_path / "fpga.toml" if toml else tmp_path / "meson.build").write_text(toml)
    for folder in ("src", "inc"):
        (tmp_path / folder).mkdir()
    (tmp_path / "src/types.sv").write_text("package types;\n  typedef enum logic [1:0] {IDLE, RUN} state_t;\nendpackage\n")
    (tmp_path / "inc/more.svh").write_text("/* localparam LAST = 2; */ localparam LAST = 3;\n")
    (tmp_path / "src/a.sv").write_text(
        '`include "more.svh"\nmodule a(input clk);\n  types::state_t state;\n  always_ff @(posedge clk) case (state)\n'
        "    types::IDLE: state <= types::RUN;\n    types::RUN: state <= LAST;\n    LAST: state <= types::IDLE;\n  endcase\nendmodule\n"
    )
    core = new_core(tmp_path)
    fpga.activate(core)
    assert core.commands.run("fpga.value_names", signals=["a.state"]) == {"a.state": {0: "IDLE", 1: "RUN", 3: "LAST"}}


def test_a_design_with_nothing_to_run_nor_to_load_says_so(project):
    for name in ("fpga.toml", "test/counter_tb.vhd"):
        (project / name).unlink()
    (project / "src/counter.vhd").write_text("entity counter is\nport (clk : in bit);\nend entity;\n")
    commands = _core(project).commands
    with pytest.raises(ValueError, match="no test bench yet: Run > New Test Bench writes a first one"):
        commands.run("fpga.test")
    with pytest.raises(ValueError, match="nothing to build: no test bench yet, and no board, which Build > Board\u2026 chooses"):
        commands.run("fpga.build")
