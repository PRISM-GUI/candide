"""An FPGA project with a board: its bitstream, what the tools say, loading it. The tools are fake ones."""

import os
import sys
import time
import types
from concurrent.futures import ThreadPoolExecutor

import pytest

from candide.core.trust import Trust
from candide.plugins import fpga
from candide.plugins.fpga_boards import BoardError
from conftest import write_program
from plugins.test_fpga import new_core

TOOL = """
import pathlib, sys, time
name = pathlib.Path(sys.argv[0]).stem
with open("asked", "a") as asked:
    print(name, *sys.argv[1:], file=asked)
said = pathlib.Path("said_" + name + ("_detect" if "--detect" in sys.argv else ""))
if said.exists():
    print(said.read_text(), flush=True)
    if "waits" in said.read_text():
        time.sleep(60)
    sys.exit(1 if "rror" in said.read_text() or "nable" in said.read_text() else 0)
if "--report" in sys.argv:
    pathlib.Path(sys.argv[sys.argv.index("--report") + 1]).write_text(
        '{"utilization": {"TRELLIS_COMB": {"available": 100, "used": 7}}, "fmax": {"clk": {"achieved": 90, "constraint": 25}}}')
if name == "ecppack":
    pathlib.Path(sys.argv[-1]).write_text("bits")
"""
TOOLS = ("yosys", "nextpnr-ecp5", "ecppack", "openFPGALoader")


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    for name in TOOLS:
        write_program(bin, name, TOOL)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src/blink.v").write_text("module blink(input clk, output led);\nendmodule\n")
    (root / "pins.lpf").write_text("one\ntwo\nthree\n")
    _write(root)
    Trust().trust(root)
    return root


def _write(root, more='board = "ulx3s"\nchip = "12F"\npins = "pins.lpf"\n'):
    (root / "fpga.toml").write_text(f'top = "blink"\nsources = ["src/*.v"]\n{more}')


@pytest.fixture
def core(project):
    core = new_core(project)
    stop = fpga.activate(core)
    yield core
    stop()


def _asked(project):
    path = project / "asked"
    return [line.split()[0] for line in path.read_text().splitlines()] if path.exists() else []


def test_build_makes_the_bitstream_and_says_how_full_the_chip_is(project, core):
    result = core.commands.run("fpga.build")
    assert result.exit_code == 0
    assert (project / "build/board/ulx3s/blink.bit").read_text() == "bits"
    assert "7.0 % of the chip's logic used, clock up to 90 MHz (25 needed)" in str(result)
    assert (core.board.now.title, core.board.now.usb) == ("ULX3S", ("0403:6015",))
    assert core.board.now.note.startswith("7.0 %")


def test_load_builds_first_and_writes_the_memory(project, core):
    assert core.commands.run("fpga.load").exit_code == 0
    assert _asked(project) == ["yosys", "nextpnr-ecp5", "ecppack", "openFPGALoader", "openFPGALoader"]
    lines = (project / "asked").read_text().splitlines()
    assert lines[-2:] == ["openFPGALoader -b ulx3s --detect", "openFPGALoader -b ulx3s build/board/ulx3s/blink.bit"]


def _wait_for(condition):
    deadline = time.monotonic() + 20
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def _detects(project, said):
    (project / "said_openFPGALoader_detect").write_text(said)


def test_the_flash_is_another_command(project, core):
    _detects(project, "model  LFE5U-12")
    core.commands.run("fpga.write_flash")
    assert (project / "asked").read_text().splitlines()[-1] == "openFPGALoader -b ulx3s -f build/board/ulx3s/blink.bit"


def test_a_design_that_does_not_build_is_not_loaded(project, core):
    (project / "said_nextpnr-ecp5").write_text("ERROR: IO 'led' is unconstrained in LPF (override this error with --lpf-allow-unconstrained)")
    result = core.commands.run("fpga.load")
    assert (result.exit_code, result.errors) == (1, 1)
    assert "openFPGALoader" not in _asked(project)
    (fact,) = core.facts.all("diagnostic")
    assert (fact.location.path, fact.location.range.start.line) == ("pins.lpf", 0)


def test_another_chip_than_the_projects_is_said_before_anything_is_written(project, core):
    _detects(project, "model  LFE5U-85")
    with pytest.raises(BoardError, match='this ULX3S has the 85F: write chip = "85F" in fpga.toml'):
        core.commands.run("fpga.load")
    assert _asked(project).count("openFPGALoader") == 1


@pytest.mark.parametrize("command", ["fpga.load", "fpga.write_flash"])
def test_stop_while_the_board_is_asked_for_its_chip_writes_nothing(project, core, command):
    _detects(project, "waits")
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(core.commands.run, command)
        _wait_for(lambda: "openFPGALoader" in _asked(project))
        core.commands.run("fpga.cancel")
        result = running.result(20)
    assert result.cancelled and str(result) == "cancelled"
    assert _asked(project).count("openFPGALoader") == 1


@pytest.mark.parametrize(
    ("said", "why"),
    [
        ("unable to open ftdi device: -3 (device not found)", "the ULX3S does not say which chip it has: unable to open ftdi device"),
        ("model  XC7A35", "the ULX3S does not say which chip it has"),
    ],
)
def test_the_flash_is_not_written_when_the_chip_is_not_known(project, core, said, why):
    """It cannot be taken back; the memory of the chip forgets, so loading goes on."""
    _detects(project, said)
    with pytest.raises(BoardError, match=why):
        core.commands.run("fpga.write_flash")
    assert _asked(project).count("openFPGALoader") == 1
    assert core.commands.run("fpga.load").exit_code == 0


def test_a_board_that_does_not_answer_shows_what_its_usb_needs(project, core, monkeypatch):
    monkeypatch.setattr(fpga, "sys", types.SimpleNamespace(platform="linux"))  # not the real one: programs are looked for as this system names them
    (project / "said_openFPGALoader").write_text("unable to open ftdi device: -3 (device not found)")
    shown = []
    core.output.observe(lambda event: shown.append(str(event)))
    result = core.commands.run("fpga.load")
    assert result.exit_code == 1
    assert 'idProduct}=="6015"' in "".join(shown)


@pytest.mark.parametrize(
    ("more", "said"),
    [
        ("", "names no board"),
        ('board = "ulx3s"\n', "pins"),
        ('board = "ulx3s"\npins = "none.lpf"\n', "none.lpf"),
        ('board = "nope"\npins = "pins.lpf"\n', "no board named nope"),
        ('board = "ulx3s"\npins = "../pins.lpf"\n', "not a file of the project"),
        ('board = "a; b"\npins = "pins.lpf"\n', "board"),
    ],
)
def test_a_project_that_cannot_be_loaded_says_why(project, core, more, said):
    _write(project, more)
    with pytest.raises(ValueError, match=said):
        core.commands.run("fpga.load")
    assert _asked(project) == []


def test_loading_asks_an_agent_always(core):
    infos = {info.name: info for info in core.commands.list()}
    assert all(infos[name].mutating and infos[name].always_asks for name in ("fpga.load", "fpga.write_flash"))
    assert not infos["fpga.build"].always_asks


def test_the_boards_tools_are_among_those_to_set_up(project, core):
    (looks,) = core.tool_checks
    assert [check.title for check in looks() if check.needed] == ["Yosys", "nextpnr-ecp5", "ecppack", "openFPGALoader"]


def test_without_a_board_there_is_none(project, core):
    _write(project, "")
    for told in list(core.workspace._observers):
        told({"fpga.toml"})
    assert core.board.now is None
    assert sys.modules["candide.plugins.fpga"] is fpga
