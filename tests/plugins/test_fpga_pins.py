"""The first file of pins of a design, by the names of its ports, and the project's file that names the board."""

import os
import shutil

import pytest

from candide.core.trust import Trust
from candide.plugins import fpga, hdl_found
from candide.plugins.fpga_boards import known_boards, read_board
from candide.plugins.fpga_pins import read_pins, wire, with_said
from candide.plugins.hdl_new_bench import header_of
from candide.plugins.hdl_project import ProjectError
from plugins.test_fpga import new_core

BLINKY = """module blinky #(parameter N = 24) (
  input clk, input button, output [1:0] led, output reg uart_tx
);
  reg [N-1:0] count = 0;
  always @(posedge clk) if (button) count <= 0; else count <= count + 1;
  assign led = count[N-1:N-2];
  always @(posedge clk) uart_tx <= 1;
endmodule
"""
ENTITY = "library ieee;\nuse ieee.std_logic_1164.all;\nentity Top is port (Clk, Reset_n : in std_logic; Leds : out std_logic_vector(7 downto 6); data : in integer);\nend entity;\n"


def _wired(board, path, text, name):
    chosen = read_board(board)
    return wire(chosen.title, chosen.family, chosen.clock, chosen.pins, header_of(path, text, name), path.endswith(".vhd"))


def test_the_ports_get_the_pins_their_names_ask_for():
    wired = _wired("tangnano20k", "a.v", BLINKY, "blinky")
    assert wired.left == ()
    for line in ('IO_LOC "clk" 4;', 'IO_LOC "button" 88;', 'IO_LOC "led[0]" 15;', 'IO_LOC "led[1]" 16;', 'IO_LOC "uart_tx" 69;', "lit by a 0"):
        assert line in wired.text


def test_a_port_that_is_not_known_is_left_with_a_question():
    wired = _wired("gatemate_evb", "a.vhd", ENTITY, "top")
    assert 'Pin_in "reset_n" Loc = "IO_SB_B7";' in wired.text  # as GHDL writes them
    assert 'Pin_out "leds[6]" Loc = "IO_SB_B6";' in wired.text
    assert wired.left == ("leds[7]", "data[?]") and "## leds[7]: which pin?" in wired.text  # the board has one LED


def test_the_width_may_be_a_parameter():
    text = "module m #(parameter N = 3) (input clk, output [N-1:0] leds, output [M:0] other); endmodule"
    assert _wired("ulx3s", "m.v", text, "m").left == ("other[?]",)
    assert 'FREQUENCY PORT "clk" 25 MHZ;' in _wired("ulx3s", "m.v", text, "m").text


@pytest.mark.parametrize("said", [3, {"leds": "a"}, {"leds": ['a"; x']}, {"clock": 4}, {"other": "a"}, {"named": {"a": "b c"}}, {"note": 3}])
def test_the_pins_of_a_board_are_plain_words(said):
    with pytest.raises(ValueError):
        read_pins(said)


def test_every_board_of_candide_says_its_pins():
    assert all(board.pins.clock and board.pins.leds for board in known_boards())


def test_the_project_file_keeps_what_it_says():
    text = '# mine\ntop = "a"\nboard = "x"  # old\nchip = "85F"\n'
    assert with_said(text, [("board", "ulx3s"), ("chip", ""), ("pins", "p.lpf")]) == '# mine\ntop = "a"\nboard = "ulx3s"\npins = "p.lpf"\n'


@pytest.fixture
def core(tmp_path):
    root = tmp_path / "blinky"
    root.mkdir()
    (root / "blinky.v").write_text(BLINKY)
    Trust().trust(root)
    core = new_core(root)
    stop = fpga.activate(core)
    yield core
    stop()


def test_a_plain_folder_gets_its_board(core):
    root, run = core.workspace.root, core.commands.run
    assert "ulx3s 12F" in run("fpga.boards")
    assert run("fpga.use_board", board="ulx3s 12F") == "ULX3S: the pins of blinky are in pins/ulx3s.lpf"
    text = (root / "fpga.toml").read_text()
    assert 'board = "ulx3s"\nchip = "12F"\npins = "pins/ulx3s.lpf"' in text and "sources" not in text.replace("sources and", "")
    assert run("fpga.pins_file") == "pins/ulx3s.lpf"
    (root / "pins/ulx3s.lpf").write_text("mine")
    assert "already says" in run("fpga.use_board", board="ulx3s 85F")
    assert (root / "pins/ulx3s.lpf").read_text() == "mine"


def test_the_file_of_pins_a_project_has_is_the_one_used(core):
    root, run = core.workspace.root, core.commands.run
    (root / "hdl").mkdir()
    (root / "hdl/top.pcf").write_text("set_io clk 35\n")
    assert run("fpga.use_board", board="icebreaker") == "iCEBreaker, with the pins hdl/top.pcf already says"
    assert 'pins = "hdl/top.pcf"' in (root / "fpga.toml").read_text() and not (root / "pins").exists()
    assert "pins/ulx3s.lpf" in run("fpga.use_board", board="ulx3s")
    (root / "hdl/other.pcf").write_text("")
    assert "are in pins/icestick.pcf" in run("fpga.use_board", board="icestick")  # which of the two is not known
    (root / "hdl/other.pcf").unlink()
    (root / "hdl/top.pcf").unlink()
    assert "are in pins/icebreaker.pcf" in run("fpga.use_board", board="icebreaker")  # not the one written for the iCEstick


def test_a_new_file_is_part_of_a_project_that_only_names_its_board(core):
    core.commands.run("fpga.use_board", board="tangnano20k")
    (core.workspace.root / "blinky_tb.v").write_text("module blinky_tb;\n  blinky dut ();\nendmodule\n")
    core.workspace._tell([(str(core.workspace.root / "blinky_tb.v"), "added")])
    assert [test.name for test in core.commands.run("fpga.model").tests] == ["blinky_tb"]


def test_what_cannot_be_a_board_is_refused(core):
    for board in ("other", "ulx3s 99F"):
        with pytest.raises(ValueError):
            core.commands.run("fpga.use_board", board=board)
    assert not (core.workspace.root / "fpga.toml").exists()


@pytest.mark.skipif(os.name == "nt", reason="links need rights there")
def test_nothing_is_written_through_a_link(core, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (core.workspace.root / "pins").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="link"):
        core.commands.run("fpga.use_board", board="tangnano20k")
    assert not list((tmp_path / "elsewhere").iterdir())


def test_a_folder_with_two_tops_asks_which(core):
    (core.workspace.root / "other.v").write_text("module other(input clk);\nendmodule\n")
    core.workspace._tell([(str(core.workspace.root / "other.v"), "added")])
    with pytest.raises(ProjectError, match='top = "..." says which'):
        core.commands.run("fpga.use_board", board="tangnano20k")
    (core.workspace.root / "fpga.toml").write_text('top = "other"\n')
    core.workspace._tell([(str(core.workspace.root / "fpga.toml"), "added")])
    assert "pins of other" in core.commands.run("fpga.use_board", board="tangnano20k")


def test_what_was_found_before_a_change_is_not_kept_after_it(core, monkeypatch):
    """A check at the side may read the project while its files change."""
    root, find, changed = core.workspace.root, hdl_found.found_in, []

    def slow(*asked):
        found = find(*asked)
        if not changed:
            changed.append((root / "fpga.toml").write_text('top = "other"\n'))
            core.workspace._tell([(str(root / "fpga.toml"), "added")])
        return found

    monkeypatch.setattr(hdl_found, "found_in", slow)
    (root / "other.v").write_text("module other(input clk);\nendmodule\n")
    core.workspace._tell([(str(root / "other.v"), "added")])
    assert changed
    assert "pins of other" in core.commands.run("fpga.use_board", board="tangnano20k")


@pytest.mark.parametrize("board", ["tangnano20k", "ulx3s 85F", "gatemate_evb", "icebreaker", "icestick", "ice40_hx8k"])
def test_the_real_tools_make_a_bitstream(core, board):
    if shutil.which("nextpnr-ecp5") is None:
        pytest.skip("the FPGA tools are not here")
    if board == "gatemate_evb":  # one LED
        (core.workspace.root / "blinky.v").write_text(BLINKY.replace("output [1:0] led", "output led").replace("count[N-1:N-2]", "count[N-1]"))
    if board in ("icestick", "ice40_hx8k"):  # no button
        (core.workspace.root / "blinky.v").write_text("module blinky(input clk, output reg [1:0] led);\n  always @(posedge clk) led <= led + 1;\nendmodule\n")
    core.commands.run("fpga.use_board", board=board)
    result = core.commands.run("fpga.build")
    assert result.exit_code == 0, [fact.message for fact in core.facts.all("diagnostic")]
