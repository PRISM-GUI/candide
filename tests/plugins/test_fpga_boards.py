"""The boards as data, and the command lines each family of chips needs."""

import json
import pathlib

import pytest

from candide.core.trust import user_settings
from candide.plugins.fpga_boards import Asked, BoardError, chip_found, load_steps, read_board, report_text, steps, usb_rights
from candide.plugins.hdl_design import Reading

LISTED = sorted(path.stem for path in (pathlib.Path(read_board.__code__.co_filename).parent.parent / "boards").glob("*.toml"))


VERILOG = Reading("blink", "verilog", files=("src/blink.v",))


def _plan(name, chip="", design=VERILOG):
    board = read_board(name)
    return steps(board, board.chip(chip), design, "pins/it", str)


def test_the_boards_are_there():
    assert LISTED == ["gatemate_evb", "ice40_hx8k", "icebreaker", "icestick", "tangnano20k", "ulx3s", "upduino"]
    for name in LISTED:
        board = read_board(name)
        assert board.title and board.clock and board.chips and steps(board, board.chip(""), VERILOG, "p", str)


def test_the_tang_nano_20k():
    plan = _plan("tangnano20k")
    out = "build/board/tangnano20k"
    assert plan.bitstream == f"{out}/blink.fs"
    assert [" ".join(step) for step in plan.steps] == [
        f"yosys -q -f verilog -sv -p synth_gowin -top blink -family gw2a -json {out}/blink.json src/blink.v",
        f"nextpnr-himbaechel -q --device GW2AR-LV18QN88C8/I7 --vopt family=GW2A-18C --vopt cst=pins/it --json {out}/blink.json"
        f" --write {out}/blink.pnr.json --freq 27 --report {out}/report.json",
        f"gowin_pack -c -d GW2A-18C -o {out}/blink.fs {out}/blink.pnr.json",
    ]


def test_the_ulx3s_has_four_chips():
    plan = _plan("ulx3s", "12F")
    out = "build/board/ulx3s"
    assert [" ".join(step) for step in plan.steps] == [
        f"yosys -q -f verilog -sv -p synth_ecp5 -top blink -json {out}/blink.json src/blink.v",
        f"nextpnr-ecp5 -q --12k --package CABGA381 --speed 6 --lpf pins/it --json {out}/blink.json --textcfg {out}/blink.config"
        f" --write {out}/blink.pnr.json --freq 25 --report {out}/report.json",
        f"ecppack --compress --input {out}/blink.config --bit {out}/blink.bit",
    ]
    assert "--85k" in _plan("ulx3s").steps[1]
    with pytest.raises(BoardError, match="ULX3S has 85F, 45F, 25F or 12F, not 99F"):
        read_board("ulx3s").chip("99F")


def test_the_gatemate_board():
    out = "build/board/gatemate_evb"
    assert [" ".join(step) for step in _plan("gatemate_evb").steps] == [
        f"yosys -q -f verilog -sv -p synth_gatemate -top blink -luttree -nomx8 -json {out}/blink.json src/blink.v",
        f"nextpnr-himbaechel -q --device=CCGM1A1 --router router2 --vopt ccf=pins/it --vopt out={out}/blink.txt --json {out}/blink.json"
        f" --write {out}/blink.pnr.json --freq 10 --report {out}/report.json",
        f"gmpack {out}/blink.txt {out}/blink.bit",
    ]


def test_the_boards_of_the_ice40():
    out = "build/board/icebreaker"
    assert [" ".join(step) for step in _plan("icebreaker").steps] == [
        f"yosys -q -f verilog -sv -p synth_ice40 -top blink -device u -dsp -json {out}/blink.json src/blink.v",
        f"nextpnr-ice40 -q --up5k --package sg48 --pcf pins/it --json {out}/blink.json --asc {out}/blink.asc"
        f" --write {out}/blink.pnr.json --freq 12 --report {out}/report.json",
        f"icepack {out}/blink.asc {out}/blink.bin",
    ]
    assert "-dsp" not in _plan("icestick").steps[0][-2]
    assert load_steps(read_board("ice40_hx8k"), "a.bin", False, str) == ("iceprog", "-S", "a.bin")
    assert load_steps(read_board("icestick"), "a.bin", True, str) == ("iceprog", "a.bin")
    assert [name for name in LISTED if read_board(name).only_flash] == ["icebreaker", "icestick", "upduino"]


def test_what_makes_the_design_comes_first_and_its_own_pins_are_taken():
    design = Reading("Top", "python", (("python", "it"),), "script it.ys; ", pins="made.pins")
    first, second, third, _ = _plan("ulx3s", design=design).steps
    assert first == ("python", "it")
    assert second[-1].startswith("script it.ys; synth_ecp5 -top Top ")
    assert third[third.index("--lpf") + 1] == "made.pins" == _plan("ulx3s", design=design).pins


def _gowin_steps(said="", **asked):
    board = read_board("tangnano20k")
    design = Reading("Top", "python", (("python", "it"),), "script it.ys; ", pins="made.pins", options="Top.options")
    _python, _yosys, placer, packer = steps(board, board.chip(""), design, "", str, lambda _path: said, Asked(**asked)).steps
    return placer[placer.index("--freq") + 1], [word for word in packer if word.endswith("_as_gpio")]


def test_the_clock_and_the_freed_pins_are_those_asked_for_else_the_platforms_else_the_boards():
    assert _gowin_steps() == ("27", [])
    assert _gowin_steps("-noflatten\nclock=48.0\nfree=mspi\nfree=sspi") == ("48", ["--sspi_as_gpio", "--mspi_as_gpio"])
    assert _gowin_steps("clock=48.0\nfree=mspi", clock=74.25, free_pins=()) == ("74.25", [])
    assert _gowin_steps("clock=1;x\nfree=x --output=/etc/x") == ("27", [])


def test_a_design_that_is_not_in_python_asks_for_them_too():
    board = read_board("tangnano20k")
    made = list(steps(board, board.chip(""), VERILOG, "p", str, asked=Asked(48, ("mspi",))).steps)
    assert "48" in made[1] and "--mspi_as_gpio" in made[2]


def test_loading_writes_the_memory_and_the_flash_only_when_told():
    board = read_board("tangnano20k")
    assert load_steps(board, "a.fs", False, str) == ("openFPGALoader", "-b", "tangnano20k", "a.fs")
    assert load_steps(board, "a.fs", True, str) == ("openFPGALoader", "-b", "tangnano20k", "-f", "a.fs")


def test_the_chip_a_board_says_it_has():
    board = read_board("ulx3s")
    assert chip_found(board, ["idcode 0x41113043", "model  LFE5U-85"]) == "85F"
    assert chip_found(board, ["unable to open"]) == ""


def test_a_board_of_the_users_own():
    folder = user_settings() / "boards"
    folder.mkdir(parents=True)
    text = (pathlib.Path(read_board.__code__.co_filename).parent.parent / "boards/tangnano20k.toml").read_text()
    (folder / "mine.toml").write_text(text.replace("Tang Nano 20K", "Mine"))
    assert read_board("mine").title == "Mine"
    with pytest.raises(BoardError, match="no board named other; there are gatemate_evb, ice40_hx8k, icebreaker, icestick, mine, tangnano20k, ulx3s, upduino"):
        read_board("other")


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ('loader = "tangnano20k"', 'loader = "--write-flash"'),
        ('loader = "tangnano20k"', 'loader = "a b"'),
        ('family = "gowin"', 'family = "rm"'),
        ('part = "GW2A-18C"', 'part = "x; exec -- ls"'),
        ('part = "GW2A-18C"', 'part = 3'),
        (', part = "GW2A-18C"', ""),
        ("clock = 27", 'clock = "27"'),
        ('usb = "0403:6010"', 'usb = "0403"'),
        ("title", "[title"),
    ],
)
def test_a_board_file_holds_plain_words_only(a, b):
    folder = user_settings() / "boards"
    folder.mkdir(parents=True)
    text = (pathlib.Path(read_board.__code__.co_filename).parent.parent / "boards/tangnano20k.toml").read_text()
    assert a in text
    (folder / "mine.toml").write_text(text.replace(a, b, 1))
    with pytest.raises(BoardError, match="mine.toml"):
        read_board("mine")


def test_how_full_the_chip_is():
    report = {
        "fmax": {"clk": {"achieved": 183.4, "constraint": 27.0}, "slow": {"achieved": 90.0, "constraint": 10.0}},
        "utilization": {"LUT4": {"available": 20736, "used": 2100}, "DFF": {"available": 15552, "used": 26}, "PLL": {"available": 0, "used": 0}},
    }
    assert report_text(json.dumps(report), "gowin") == "10.1 % of the chip's logic used, clock up to 183 MHz (27 needed)"
    was = json.dumps(report).replace("2100", "2112").replace("183.4", "170.2")
    assert report_text(json.dumps(report), "gowin", was) == (
        "10.1 % of the chip's logic (-12) used, clock up to 183 MHz (27 needed, 170 before)"
    )
    assert report_text(json.dumps(report), "gowin", json.dumps(report)) == report_text(json.dumps(report), "gowin", "{") == report_text(
        json.dumps(report), "gowin"
    )
    report["utilization"]["BSRAM"] = {"available": 46, "used": 16}
    assert report_text(json.dumps({**report, "fmax": {}}), "gowin") == "10.1 % of the chip's logic and 35 % of its memory used"
    report["utilization"]["BSRAM"]["used"] = 0
    assert report_text(json.dumps({**report, "fmax": {}}), "gowin") == "10.1 % of the chip's logic used"
    assert [report_text(wrong, "gowin") for wrong in ("{}", "no", "[]", json.dumps(report).replace("20736", "0"))] == [""] * 4


def test_the_usb_rights_are_shown_for_that_board_only():
    text = "\n".join(usb_rights(read_board("tangnano20k")))
    assert 'ATTRS{idVendor}=="0403", ATTRS{idProduct}=="6010"' in text and "sudo" in text
