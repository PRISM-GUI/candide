"""The whole chip's outline: the kind of each of its tiles, from what nextpnr says a tile holds, the arguments that make nextpnr
write it, and the file that is kept."""

import json
import os
import threading
import time
from types import SimpleNamespace

import pytest

from candide.core.runner import LocalRunner
from candide.core.syntax_download import default_folder
from candide.core.trust import Trust
from candide.hdl_helper.chip_outline import kind_of, outline
from candide.plugins import chip_outline
from candide.plugins.chip_outline import SCRIPT, ChipOutlines, outline_argv, read
from candide.plugins.fpga_boards import read_board
from conftest import write_program

# What a tile of each family holds, as nextpnr names it, and the kind it is.
TILES = {
    "ice40": [
        ({"ICESTORM_LC"}, "logic"), ({"SB_IO"}, "pins"), ({"ICESTORM_RAM"}, "memory"), ({"ICESTORM_DSP"}, "arithmetic"),
        ({"ICESTORM_SPRAM", "SB_SPI"}, "memory"), ({"SB_GB", "SB_IO"}, "pins"), ({"ICESTORM_PLL", "SB_GB", "SB_IO"}, "pins"),
        ({"IO_I3C"}, "pins"), ({"SB_RGBA_DRV"}, "other"), ({"SB_GB"}, "clocks"), ({"ICESTORM_HFOSC"}, "other"), ({"SB_SPI"}, "other"),
    ],
    "ecp5": [
        ({"TRELLIS_COMB", "TRELLIS_FF", "TRELLIS_RAMW"}, "logic"),  # a small memory made of the tile's own LUTs: still logic
        ({"DP16KD"}, "memory"), ({"MULT18X18D"}, "arithmetic"), ({"ALU54B"}, "arithmetic"), ({"SIOLOGIC", "TRELLIS_IO"}, "pins"),
        ({"IOLOGIC", "TRELLIS_IO"}, "pins"), ({"EHXPLLL"}, "clocks"), ({"DLLDELD"}, "clocks"),
    ],
    "gowin": [
        ({"LUT4", "DFF", "ALU", "MUX2_LUT5"}, "logic"), ({"LUT4", "DFF", "RAM16SDP4"}, "logic"),
        ({"IOB", "IOLOGICI", "IOLOGICO"}, "pins"), ({"BSRAM"}, "memory"),
        ({"DSP", "MULT18X18", "MULT9X9", "PADD18"}, "arithmetic"), ({"BUFG"}, "clocks"), ({"DCS", "DQCE"}, "clocks"),
    ],
    "gatemate": [
        ({"CPE_LT_L", "CPE_FF_L", "CPE_COMP", "CPE_BRIDGE"}, "logic"), ({"GPIO", "IOSEL"}, "pins"),
        ({"CPE_LT_L", "RAM"}, "memory"), ({"CPE_LT_U", "RAM_HALF_L"}, "memory"), ({"CLKIN", "GLBOUT", "PLL"}, "clocks"),
        ({"SERDES"}, "other"),
    ],
}


@pytest.mark.parametrize("names, kind", [each for family in TILES.values() for each in family])
def test_the_kind_of_a_tile_is_the_first_of_what_it_holds(names, kind):
    assert kind_of(names) == kind


def test_a_tile_nothing_is_known_of_is_of_no_kind():
    assert kind_of(()) == kind_of({"NOT_A_BEL"}) == "other"


def test_the_tiles_of_the_chip_are_written_by_kind():
    bels = {(0, 0): ["ICESTORM_LC"], (1, 0): ["ICESTORM_LC"], (2, 0): ["ICESTORM_RAM"], (3, 1): ["SB_IO"], (4, 1): ["SB_RGBA_DRV"]}
    assert outline(bels) == {"logic": [[0, 0], [1, 0]], "memory": [[2, 0]], "arithmetic": [], "pins": [[3, 1]], "clocks": [], "other": [[4, 1]]}
    assert outline({}) == {kind: [] for kind in ("memory", "arithmetic", "logic", "pins", "clocks", "other")}


GOOD = json.dumps({"tiles": {"logic": [[0, 0], [1, 0]], "memory": [[4, 2]]}})


def test_the_outline_says_which_tile_holds_what():
    found = read(GOOD)
    assert found.height == 3
    assert found.tiles["logic"] == ((0, 0), (1, 0)) and found.tiles["memory"] == ((4, 2),)
    assert found.tiles["clocks"] == () and found.tiles["other"] == ()


@pytest.mark.parametrize("text", [
    "", "not json", "[]", "{}", '{"tiles": 3}', '{"tiles": {"logic": 3}}', '{"tiles": {"logic": [[0]]}}',
    '{"tiles": {"logic": [[0, 0, 0]]}}', '{"tiles": {"logic": [["0", 0]]}}', '{"tiles": {"logic": [[0.5, 0]]}}',
    '{"tiles": {"logic": [[true, 0]]}}', '{"tiles": {"logic": [[-1, 0]]}}', '{"tiles": {"logic": [[0, 10000]]}}',
    '{"tiles": {"logic": []}}', '{"tiles": {"unknown": [[0, 0]]}}',
])
def test_an_outline_that_is_not_one_is_refused(text):
    with pytest.raises(ValueError):
        read(text)


def test_an_outline_of_too_many_tiles_is_refused():
    many = {"tiles": {"logic": [[number % 10000, number // 10000] for number in range(400_001)]}}
    with pytest.raises(ValueError, match="400000"):
        read(json.dumps(many))


def test_nextpnr_is_run_on_the_script_rather_than_on_a_design():
    said = {
        ("icebreaker", ""): ("nextpnr-ice40", "--up5k", "--package", "sg48", "--run", str(SCRIPT)),
        ("ulx3s", "85F"): ("nextpnr-ecp5", "--85k", "--package", "CABGA381", "--speed", "6", "--run", str(SCRIPT)),
        ("tangnano20k", ""): ("nextpnr-himbaechel", "--device", "GW2AR-LV18QN88C8/I7", "--vopt", "family=GW2A-18C", "--run", str(SCRIPT)),
        ("gatemate_evb", ""): ("nextpnr-himbaechel", "--device=CCGM1A1", "--run", str(SCRIPT)),
    }
    for (name, chip), argv in said.items():
        board = read_board(name)
        assert outline_argv(board, board.chip(chip), lambda program: program) == argv


def test_the_rows_of_what_a_chip_has_are_of_the_kinds_of_the_outline():
    assert {name: chip_outline.kind_of_use(name) for name in ("Logic", "Small memories", "Memory blocks", "Multipliers", "Pins", "Clock lines")} == {
        "Logic": "logic", "Small memories": "logic", "Memory blocks": "memory", "Multipliers": "arithmetic", "Pins": "pins", "Clock lines": "clocks",
    }
    assert chip_outline.kind_of_use("ODDR") == chip_outline.kind_of_use("GSR") == "other"
    assert set(chip_outline.WORDS) == {"logic", "memory", "arithmetic", "pins", "clocks", "other"}
    assert all(chip_outline.colour_of(kind, light) for kind in chip_outline.WORDS for light in (True, False))


TOOL = """
import json, os, pathlib, sys, time
if os.listdir():
    sys.exit("not run in a folder of its own")
with open(os.environ["ASKED"], "a") as asked:
    print(*sys.argv[1:], file=asked)
if os.environ.get("FAILS"):
    print("ERROR: nothing is placed on this chip")
    sys.exit(1)
if os.environ.get("SLOW"):
    time.sleep(60)
text = "{}" if os.environ.get("WRONG") else json.dumps({"tiles": {"logic": [[0, 0]], "memory": [[1, 1]]}})
pathlib.Path(os.environ["CANDIDE_CHIP_OUTLINE"]).write_text(text)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    tool = write_program(bin, "nextpnr-ice40", TOOL)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.setenv("ASKED", str(root / "asked"))
    return SimpleNamespace(root=root, board=read_board("icebreaker"), tool=str(tool), cache=default_folder().parent / chip_outline.FOLDER)


def _outlines(project, say_board: bool = True) -> ChipOutlines:
    tool = project.tool
    return ChipOutlines(project.root, lambda: project.board if say_board else None, lambda: "", LocalRunner(), lambda name: tool)


def _asked(project) -> list[str]:
    path = project.root / "asked"
    return path.read_text().splitlines() if path.exists() else []


def _made(outlines: ChipOutlines, seconds: float = 20):
    """The outline that nextpnr is asked for; None when it does not come."""
    came = threading.Event()
    assert outlines.outline(came.set) is None
    return outlines.outline(came.set) if came.wait(seconds) else None


def _ended() -> bool:
    return not any(thread.name == "chip-outline" for thread in threading.enumerate())


def _wait_for_the_end() -> None:
    until = time.monotonic() + 20
    while not _ended() and time.monotonic() < until:
        time.sleep(0.02)
    assert _ended()


def test_the_outline_of_a_chip_is_run_by_nextpnr_and_then_read_from_the_cache(project):
    Trust().trust(project.root)
    first = _made(_outlines(project))
    assert first.height == 2 and first.tiles["memory"] == ((1, 1),)
    _wait_for_the_end()
    assert [path.suffix for path in project.cache.iterdir()] == [".json"]
    assert _outlines(project).outline(list) == first and len(_asked(project)) == 1  # run once: a chip's outline never changes
    os.utime(project.tool, (1, 1))
    assert _made(_outlines(project)) == first and len(_asked(project)) == 2  # another nextpnr may name more


def test_nothing_is_run_in_a_project_that_is_not_trusted(project):
    assert _outlines(project).outline(list) is None and _ended()
    assert _asked(project) == [] and not project.cache.exists()


@pytest.mark.parametrize("said", ["FAILS", "WRONG"])
def test_a_run_that_goes_wrong_gives_nothing_keeps_nothing_and_is_not_done_again(project, monkeypatch, said):
    Trust().trust(project.root)
    monkeypatch.setenv(said, "1")
    outlines = _outlines(project)
    for _ in range(3):
        assert outlines.outline(list) is None
        _wait_for_the_end()
    assert len(_asked(project)) == 1 and list(project.cache.iterdir()) == []


def test_a_run_ends_with_the_project(project, monkeypatch):
    Trust().trust(project.root)
    monkeypatch.setenv("SLOW", "1")
    outlines = _outlines(project)
    assert outlines.outline(list) is None  # and does not wait for it
    until = time.monotonic() + 20
    while not _asked(project) and time.monotonic() < until:
        time.sleep(0.02)
    outlines.stop()
    _wait_for_the_end()
    assert list(project.cache.iterdir()) == [] and _outlines_after_stop_run_nothing(outlines, project)


def _outlines_after_stop_run_nothing(outlines: ChipOutlines, project) -> bool:
    return outlines.outline(list) is None and _ended() and len(_asked(project)) == 1


def test_a_project_that_names_no_board_has_no_outline(project):
    Trust().trust(project.root)
    assert _outlines(project, say_board=False).outline(list) is None and _ended() and _asked(project) == []


def test_a_file_kept_by_an_older_candide_is_made_again(project):
    Trust().trust(project.root)
    assert _made(_outlines(project)) is not None
    (kept,) = project.cache.glob("*.json")
    kept.write_text("{}")
    assert _made(_outlines(project)) is not None and len(_asked(project)) == 2
