"""FPGA projects in Python: Candide's helper with small stand-ins for Amaranth and Migen, and fake tools."""

import importlib.util
import os
import pathlib
import sys

import pytest

from candide.core.build_system import build_system
from candide.core.core import open_workspace
from candide.core.soc import Peripheral, Soc
from candide.core.trust import Trust
from candide.core.vcd import read_vcd
from candide.plugins import fpga
from candide.plugins.hdl_blocks import Design
from candide.plugins.hdl_design import HdlDesign, RunsCode
from candide.plugins.hdl_netlist import BlocksError
from candide.plugins.hdl_project import ProjectError
from candide.plugins.hdl_python import HELPER, board_text
from conftest import write_program
from plugins.hdl_libraries import AMARANTH, MIGEN, make_environment
from plugins.test_fpga import new_core
from plugins.test_fpga_load import TOOL, TOOLS

BLINK = """from amaranth import Elaboratable


class Blink(Elaboratable):
    def elaborate(self, platform):
        return None


class Top(Elaboratable):
    def elaborate(self, platform):
        Blink()
"""
SIM = """from amaranth.sim import Simulator

from blink import Blink


def bench():
    yield 10_000
    assert LIT, "the LED is dark"
    yield 5_000


sim = Simulator(Blink())
sim.add_testbench(bench)
sim.run()
"""
MIGEN_SIM = """from migen.sim import run_simulation


def bench():
    yield 5
    assert LIT, "the LED is dark"
    yield 5


run_simulation(None, bench())
"""
TOML = 'top = "Top"\nsources = ["src/*.py"]\ntests = ["test/*.py"]\n'
BOARD = "from amaranth.vendor import Platform\n\n\nclass Broken(Platform):\n    def build(self, *_args, **_more):\n        raise ValueError('no pin 99')\n"


def _write(root, **files):
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin, root = tmp_path / "bin", tmp_path / "project"
    bin.mkdir()
    for name in TOOLS:
        write_program(bin, name, TOOL)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    _write(root, **{
        "pyproject.toml": '[project]\nname = "it"\nversion = "1"\ndependencies = ["amaranth>=0.5"]\n',
        "src/blink.py": BLINK, "src/board.py": BOARD, "test/blink_sim.py": SIM.replace("LIT", "True"),
    })
    make_environment(root, amaranth=AMARANTH, migen=MIGEN)
    Trust().trust(root)
    return root


@pytest.fixture
def core(project):
    core = new_core(project)
    stop = fpga.activate(core)
    yield core
    stop()


def _changed(core, *paths):
    for told in list(core.workspace._observers):
        told(set(paths))


def _of(core, bench="blink_sim"):
    return core.commands.run("fpga.simulate", bench=bench), core.commands.run("fpga.simulated", bench=bench)


def test_a_library_of_designs_is_a_python_package_and_no_design(tmp_path):
    """litex-boards: a file for each board, each with the same class."""
    from candide.plugins.hdl_python import is_a_library

    board = "from litex.soc.integration.soc_core import SoCCore\nclass _CRG(LiteXModule):\n    pass\nclass BaseSoC(SoCCore):\n    pass\n"
    write = lambda files: [(tmp_path / name).write_text(text) for name, text in files.items()]  # noqa: E731
    write({"setup.py": "", "pyproject.toml": '[project]\nname = "boards"\ndependencies = ["litex"]\n[build-system]\nrequires = []\nbuild-backend = "x"\n'})
    write({f"board{n}.py": board for n in range(20)})
    files = [path.name for path in tmp_path.iterdir()]
    assert is_a_library(tmp_path, files, pathlib.Path.read_text)
    assert not is_a_library(tmp_path, files[:8], pathlib.Path.read_text)  # one's own, whose top module Candide asks for
    opened = open_workspace(tmp_path)
    try:
        assert build_system(opened) is None
    finally:
        opened.close()
    write(dict.fromkeys(("sim.py", "test_boards.py"), "from migen.sim import run_simulation\nrun_simulation(x)\n"))
    assert is_a_library(tmp_path, [*files, "test_boards.py"], pathlib.Path.read_text)
    assert not is_a_library(tmp_path, [*files, "sim.py"], pathlib.Path.read_text)


def test_a_python_project_that_asks_for_amaranth_needs_no_file_of_candides(project, core):
    model = core.commands.run("fpga.model")
    assert [(test.name, test.path, test.line) for test in model.tests] == [("blink_sim", "test/blink_sim.py", 11)]
    result, run = _of(core)
    assert result.exit_code == 0 and run.ok
    assert read_vcd(run.waves).end == 15_000


def test_a_python_project_without_it_is_left_alone(tmp_path):
    _write(tmp_path, **{"pyproject.toml": '[project]\nname = "it"\nversion = "1"\ndependencies = ["numpy"]\n', "a.py": SIM})
    assert not fpga.activate.wanted(new_core(tmp_path))


def test_a_failed_assertion_has_its_line_and_its_time(project, core):
    _write(project, **{"test/blink_sim.py": SIM.replace("LIT", "False")})
    result, run = _of(core)
    assert (result.errors, result.failed_tests) == (1, ("blink_sim",))
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line, fact.message) == ("test/blink_sim.py", 7, "the LED is dark")
    assert run.failed_at.in_units_of(-15) == 10_000
    assert read_vcd(run.waves).end == 10_000


def test_migen_is_simulated_too(project, core):
    _write(project, **{"test/migen_sim.py": MIGEN_SIM.replace("LIT", "False")})
    _changed(core, "test/migen_sim.py")
    result, run = _of(core, "migen_sim")
    assert result.failed_tests == ("migen_sim",)
    assert run.failed_at.in_units_of(-9) == 5
    assert (read_vcd(run.waves).end, read_vcd(run.waves).exponent) == (5, -9)


TWO = """
import os
import pathlib

os.environ["PYTEST_CURRENT_TEST"] = "a.py::test_again[3/4] (call)"

def again(wait):
    yield wait
    assert wait != 7, "wrong"


for wait in (3, 7, 9):
    each = Simulator(Blink())
    each.add_testbench(lambda wait=wait: again(wait))
    try:
        each.run()
    except AssertionError:
        failed = True
"""


def test_each_simulation_of_a_file_has_its_waves(project, core):
    _write(project, **{"test/blink_sim.py": SIM.replace("LIT", "True") + TWO.replace("wait != 7", "True")})
    _result, run = _of(core)
    found = core.commands.run("fpga.simulations")
    assert [each.title for each in found] == ["blink_sim", "blink_sim: 1", *(f"blink_sim: {number} test_again[3_4]" for number in (2, 3, 4))]
    assert [read_vcd(each.waves).end for each in found] == [9, 15_000, 3, 7, 9]
    assert run.note == "The last of 4 simulations"


def test_the_first_simulation_that_fails_is_the_one_shown(project, core):
    _write(project, **{"test/blink_sim.py": SIM.replace("LIT", "True") + TWO + "assert not failed\n"})
    _result, run = _of(core)
    assert read_vcd(run.waves).end == 7 and run.note == "The first that failed of 4 simulations"
    assert [read_vcd(each.waves).end for each in core.commands.run("fpga.simulations")[1:]] == [15_000, 3, 7, 9]


def test_migens_simulations_have_theirs_too(project, core):
    _write(project, **{"test/migen_sim.py": MIGEN_SIM.replace("LIT", "True") + "run_simulation(None, iter([4]))\n"})
    _changed(core, "test/migen_sim.py")
    _result, run = _of(core, "migen_sim")
    assert [read_vcd(each.waves).end for each in core.commands.run("fpga.simulations")] == [4, 10, 4]


def test_a_simulation_that_never_ends_is_stopped_when_the_project_says_so(project, core):
    _write(project, **{"fpga.toml": TOML + 'stop = "1 ns"\n', "test/blink_sim.py": SIM.replace("yield 5_000", "while True: yield 5_000").replace("LIT", "1")})
    _changed(core, "fpga.toml")
    result, run = _of(core)
    assert result.exit_code == 0 and "Stopped after 1 ns" in run.note
    assert read_vcd(run.waves).end == 1_000_000


def test_a_file_that_does_not_run_says_where(project, core):
    _write(project, **{"test/blink_sim.py": SIM.replace("import Blink", "import Blinck")})
    core.commands.run("fpga.simulate")
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line) == ("test/blink_sim.py", 2) and "Blinck" in fact.message


def test_a_file_that_simulates_nothing_is_no_success(project, core):
    _write(project, **{"test/blink_sim.py": SIM.replace("sim.run()", "")})
    assert _of(core)[0].errors == 1
    assert "simulated nothing" in core.facts.all("diagnostic")[0].message


def test_the_bitstream_is_made_from_what_amaranth_writes(project, core):
    _write(project, **{"fpga.toml": TOML + 'board = "ulx3s"\nplatform = "amaranth.vendor:Platform"\n'})
    _changed(core, "fpga.toml")
    result = core.commands.run("fpga.build")
    assert result.exit_code == 0 and "7.0 % of the chip's logic used" in str(result)
    out = "build/board/ulx3s/Top"
    yosys, placed, _packed = (project / "asked").read_text().splitlines()
    assert yosys == f"yosys -q -f verilog -sv -p script {out}.ys; synth_ecp5 -top Top -json {out}.json"
    assert f"--lpf {out}.pins" in placed and (project / f"{out}.pins").read_text() == "IO_LOC"
    assert (project / f"{out}.ys").read_text().splitlines() == ['read_verilog -sv "build/board/ulx3s/pll.v"', f'read_rtlil "{out}.il"']


WITH_OPTIONS = """import amaranth.vendor


class Platform(amaranth.vendor.Platform):
    synth_opts = {!r}
"""


def test_what_a_platform_adds_to_the_synthesis_is_taken_when_it_is_known(project, core):
    options = "-abc9 -nowidelut ;exec -- touch /tmp/x; -run a:b -json /etc/x -abc9 !touch"
    _write(project, **{"fpga.toml": TOML + 'board = "ulx3s"\nplatform = "board:Platform"\n', "src/board.py": WITH_OPTIONS.format(options)})
    _changed(core, "fpga.toml")
    result = core.commands.run("fpga.build")
    out = "build/board/ulx3s/Top"
    assert (project / "asked").read_text().splitlines()[0] == (
        f"yosys -q -f verilog -sv -p script {out}.ys; synth_ecp5 -top Top -abc9 -nowidelut -json {out}.json"
    )
    assert "not taken from the platform's options: ;exec, --, touch, /tmp/x;, -run, and 2 more" in result.note
    _write(project, **{"src/board.py": WITH_OPTIONS.format("")})
    assert "not taken" not in core.commands.run("fpga.build").note
    assert "-abc9" not in (project / "asked").read_text().splitlines()[3]


def test_a_description_of_the_board_that_is_wrong_says_where(project, core):
    _write(project, **{"fpga.toml": TOML + 'board = "ulx3s"\nplatform = "board:Broken"\n'})
    _changed(core, "fpga.toml")
    assert core.commands.run("fpga.build").errors == 1
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line, fact.message) == ("src/board.py", 5, "ValueError: no pin 99")
    assert not (project / "asked").exists()


def test_without_a_board_a_build_makes_the_design(project, core):
    assert core.commands.run("fpga.build").exit_code == 0
    assert "Top Top" in (project / "build/design/Top.il").read_text()
    assert '\\src "src/blink.py:7"' in (project / "build/design/Top.il").read_text()


def test_two_modules_that_may_be_the_top_are_said_not_chosen(project, core):
    _write(project, **{"src/other.py": BLINK.replace("Blink()", "").replace("Blink", "Led").replace("Top", "Other")})
    _changed(core, "src/other.py")
    with pytest.raises(ProjectError, match="Led or Other or Top|Top or Led or Other"):
        core.commands.run("fpga.build")


def test_nothing_of_the_project_runs_before_it_is_trusted_or_without_its_environment(project, core):
    Trust().distrust(project)
    with pytest.raises(ValueError, match="trust"):
        core.commands.run("fpga.simulate")
    Trust().trust(project)
    (project / ".venv/pyvenv.cfg").rename(project / ".venv/not.cfg")
    with pytest.raises(ValueError, match="Amaranth needs the project's Python environment: Run > Python Environment"):
        core.commands.run("fpga.simulate")


def test_what_it_needs_is_listed(project, core):
    (looks,) = core.tool_checks
    assert {check.title: bool(check.found) for check in looks()} == {"Amaranth": True, "Yosys": True}
    _write(project, **{"src/soc.py": "from litex.soc import SoCCore\n\n\nclass Soc(SoCCore):\n    pass\n"})
    _changed(core, "src/soc.py")
    assert "RISC-V compiler" in {check.title for check in looks()}


def test_a_design_in_python_is_run_for_its_diagram_only_when_asked(project, core):
    ran = project / "ran"
    _write(project, **{"src/blink.py": f"open({str(ran)!r}, 'w')\n" + BLINK})
    _changed(core, "src/blink.py")
    with pytest.raises(RunsCode, match="Read Again"):
        core.commands.run("fpga.blocks")
    assert not ran.exists()
    assert next(info for info in core.commands.list() if info.name == "fpga.read_design").needs_approval({})
    try:
        core.commands.run("fpga.read_design")
    except BlocksError as error:  # the stand-in for Yosys writes no netlist
        assert "netlist" in str(error)
    assert ran.exists()


def test_a_design_reached_through_a_link_is_not_looked_at_when_nothing_names_it(tmp_path):
    root, outside = tmp_path / "project", tmp_path / "outside.py"
    root.mkdir()
    outside.write_text(BLINK.replace("Top", "Secret"))
    (root / "linked.py").symlink_to(outside)
    (root / "blink.py").write_text(BLINK)
    (root / "pyproject.toml").write_text('[project]\nname = "x"\ndependencies = ["amaranth"]\n')
    found = fpga.FpgaPlugin(new_core(root))._read_project()
    assert found.top == "Top" and found.sources == ("blink.py",)


def test_the_system_of_a_design_is_said_as_text(core, monkeypatch):
    found = [Design("top", {}, Soc("vexriscv", 0, (), (Peripheral("uart", "UART", 0xF0001000, (), 0),))), Design("top", {})]
    monkeypatch.setattr(HdlDesign, "design", lambda self, run_code=False: found.pop(0))
    said = core.commands.run("fpga.soc")
    assert "vexriscv" in said and "uart" in said and "0xf0001000" in said
    with pytest.raises(BlocksError, match="no system"):
        core.commands.run("fpga.soc")


def test_a_design_in_python_gets_its_board(project, core):
    (project / "src/board.py").unlink()
    _write(project, **{"fpga.toml": TOML})
    _changed(core, "fpga.toml", "src/board.py")
    said = core.commands.run("fpga.use_board", board="ulx3s 12F")
    assert said == 'ULX3S: src/board.py describes it. Top gets a pin with platform.request("name")'
    assert "class Platform(ULX3S_12F_Platform):" in (project / "src/board.py").read_text()
    text = (project / "fpga.toml").read_text()
    assert text.startswith(TOML) and 'board = "ulx3s"\nchip = "12F"\nplatform = "board:Platform"\n' in text
    assert core.commands.run("fpga.pins_file") == "src/board.py"
    core.commands.run("fpga.use_board", board="tangnano20k")  # what Candide wrote is written again
    assert "class Platform(GowinPlatform):" in (project / "src/board.py").read_text() and "chip" not in (project / "fpga.toml").read_text()


def test_a_board_the_user_described_is_kept(project, core):
    assert core.commands.run("fpga.use_board", board="tangnano20k") == "Tang Nano 20K, as your src/board.py describes it"
    assert (project / "src/board.py").read_text() == BOARD


def test_a_board_whose_chip_the_library_does_not_know(project, core):
    with pytest.raises(ValueError, match="Amaranth does not know the chip of the Olimex"):
        core.commands.run("fpga.use_board", board="gatemate_evb")
    assert not (project / "fpga.toml").exists()


@pytest.mark.parametrize("board, chip, said", [("tangnano20k", "", "apicula"), ("ulx3s", "85F", 'device="LFE5U-85F"'), ("gatemate_evb", "", "peppercorn"), ("icebreaker", "", "icestorm")])
def test_what_describes_a_board_to_litex(board, chip, said):
    assert said in board_text("litex", board, chip) and said in board_text("migen", board, chip)


def test_a_board_that_a_library_does_not_know():
    assert board_text("litex", "icestick", "") == board_text("amaranth", "gatemate_evb", "") == ""
    assert "UpduinoV3Platform" in board_text("amaranth", "upduino", "") and "ICEStickPlatform" in board_text("amaranth", "icestick", "")


_CLASH = """/* made by LiteX */
module Soc (
    input  wire          clk,
    output wire [2:0]    leds
);

wire          irq;
(* keep = "true" *) reg  signed [7:0] uart = 8'd0;
wire irq_;
Soc__irq irq();
Soc__uart uart (
    .irq(irq)
);
Soc__timer timer (
    .clk(clk)
);
assign leds[2] = irq;
endmodule

module Soc__irq (
);
Soc__irq__timer timer();
endmodule
"""


def test_a_module_of_litex_named_as_a_wire_is_named_apart(tmp_path):
    """A wire irq and an instance irq: Yosys fails to detect the width of irq."""
    sys.modules.pop("candide_hdl", None)
    loaded = importlib.util.spec_from_file_location("candide_hdl", HELPER)
    helper, before = importlib.util.module_from_spec(loaded), list(sys.path)
    try:
        loaded.loader.exec_module(helper)  # it takes its own folder off the path
    finally:
        sys.path[:] = before
    made = tmp_path / "soc.v"
    made.write_text(_CLASH, encoding="utf-8")
    helper._name_instances_apart(str(made))
    now = made.read_text(encoding="utf-8")
    assert "Soc__irq irq__();" in now and "Soc__uart uart_ (" in now and "Soc__timer timer (" in now and "Soc__irq__timer timer();" in now
    assert now.replace("irq__()", "irq()").replace("uart_ (", "uart (") == _CLASH
