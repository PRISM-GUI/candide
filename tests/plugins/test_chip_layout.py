"""What nextpnr says of a placed design: its places, the code and the module of each cell, the slowest path."""

import json
import pathlib
import time

import pytest

from candide.plugins.chip_layout import LayoutError, Source, branches, layout_text, outline_spans, place_text, plain, plan, read_layout, way

ROOT = pathlib.Path("/work/blink")
LIBRARY = "/opt/oss-cad-suite/bin/../share/yosys/lattice/arith_map_ccu2c.v:74.7-80.4"


def _cell(kind: str, place: str, source: str = "", drives: int | None = None) -> dict:
    said = {"type": kind, "attributes": {"NEXTPNR_BEL": place, "src": source}, "port_directions": {"O": "output", "I": "input"}, "connections": {"I": ["0"]}}
    if drives is not None:
        said["connections"]["O"] = [drives]
    return said


CELLS = {
    "d1.n_FF_Q_3": _cell("TRELLIS_FF", "X44/Y9/SLICEA.FF0", f"{LIBRARY}|src/div.v:3.36-3.41"),
    "d1.n_LUT_10": _cell("TRELLIS_COMB", "X44/Y9/SLICEB.K0", f"{LIBRARY}|src/div.v:3.36-3.41"),
    "$auto$ff.cc:338:slice$78": _cell("CPE_FF", "X45Y9/CPE_FF_L", f"{ROOT}/src/top.v:6.48-6.59|src/top.v:6.3-6.93", 7),
    "$flatten\\u2.\\fifo.$abc$1": _cell("LUT4", "X45Y11/LUT0", "../other/fifo.v:2.1-2.4"),
    "led_LUT": _cell("LUT4", "X45Y11/LUT1"),
    "never placed": {"type": "LUT4", "attributes": {}},
}
NAMES = {"d2.tick": {"bits": [7]}, "$abc$9$d2.x": {"bits": [7]}}
PLACED = json.dumps({"modules": {"small": {"cells": {}}, "top": {"cells": CELLS, "netnames": NAMES}}})


def _step(cell: str, what: str, delay: float, **more) -> dict:
    return {"delay": delay, "from": {"cell": "a"}, "to": {"cell": cell}, "type": what, **more}


REPORT = json.dumps({"critical_paths": [
    {"from": "posedge clk", "to": "<async>", "path": [_step("pin", "logic", 90)]},
    {"from": "posedge clk", "to": "posedge clk", "path": [
        _step("d1.n_LUT_10", "routing", 1.25, net="d1.n[4]", sources=["src/div.v:3.36-3.41"]), _step("d1.n_FF_Q_3", "setup", 0.5)]},
    {"from": "posedge slow", "to": "posedge slow", "path": [_step("led_LUT", "logic", 1)]},
], "utilization": {
    "TRELLIS_COMB": {"used": 3, "available": 83640}, "DP16KD": {"used": 26, "available": 208}, "GSR": {"used": 1, "available": 1},
    "PLL": {"used": 0, "available": 4}, "ODDR": {"used": 2, "available": 8},
}})


@pytest.fixture
def layout():
    return read_layout(PLACED, REPORT, ROOT)


def test_each_cell_has_its_place_its_module_and_its_lines(layout):
    said = {cell.name: (cell.x, cell.y, cell.slot, cell.part, cell.sources) for cell in layout.cells}
    assert said == {
        "d1.n_FF_Q_3": (44, 9, "SLICEA.FF0", "d1", (Source("src/div.v", 2),)),
        "d1.n_LUT_10": (44, 9, "SLICEB.K0", "d1", (Source("src/div.v", 2),)),
        "$auto$ff.cc:338:slice$78": (45, 9, "CPE_FF_L", "d2", (Source("src/top.v", 5),)),  # by the wire it drives
        "$flatten\\u2.\\fifo.$abc$1": (45, 11, "LUT0", "u2.fifo", ()),  # nothing out of the project
        "led_LUT": (45, 11, "LUT1", "", ()),
    }
    assert layout.top == "top"
    assert layout.parts() == [("d1", 1, 1), ("", 1, 0), ("d2", 0, 1), ("u2.fifo", 1, 0)]


def test_the_cells_of_a_line_of_code_and_of_a_module(layout):
    names = lambda numbers: sorted(layout.cells[number].name for number in numbers)
    assert names(layout.of_line("src/div.v", 2)) == ["d1.n_FF_Q_3", "d1.n_LUT_10"]
    assert layout.of_line("src/div.v", 9) == layout.of_line("src/div.v", 2)  # inside the block that begins there
    assert not layout.of_line("src/div.v", 1) and not layout.of_line("div.v", 2)
    assert names(layout.of_part("u2")) == ["$flatten\\u2.\\fifo.$abc$1"] and not layout.of_part("u")
    assert len(layout.of_part("")) == 5


def test_the_slowest_path_is_one_that_limits_a_clock(layout):
    assert layout.path.delay == 1.75
    assert [(step.cell, step.net, step.sources) for step in layout.path.steps] == [
        ("d1.n_LUT_10", "d1.n[4]", (Source("src/div.v", 2),)), ("d1.n_FF_Q_3", "", ())]
    said = layout_text(layout)
    assert "d1: 1 + 1" in said and "Slowest path, clk: 1.75 ns" in said and "1.25 ns routing: d1.n[4]  src/div.v:3" in said


@pytest.mark.parametrize("report", ["", "{}", "[]", '{"critical_paths": [{}]}', '{"critical_paths": 3}'])
def test_without_a_report_there_is_no_path(report):
    layout = read_layout(PLACED, report, ROOT)
    assert layout.path is None and "Slowest" not in layout_text(layout)


@pytest.mark.parametrize("placed", ["", "[]", "{}", '{"modules": {}}', '{"modules": {"top": {"cells": {}}}}', '{"modules": {"top": {"cells": {"a": 1}}}}'])
def test_a_file_without_places_is_said(placed):
    with pytest.raises(LayoutError):
        read_layout(placed, "", ROOT)


def test_cells_of_a_tile_share_it_registers_on_the_right(layout):
    drawn = plan(layout.cells)
    boxes = {layout.cells[box.cell].name: box for box in drawn.boxes}
    logic, register, below = boxes["d1.n_LUT_10"], boxes["d1.n_FF_Q_3"], boxes["led_LUT"]
    assert logic.left == 44 and logic.right == register.left < register.right < 45
    assert logic.lane == register.lane == 0 and drawn.rows[0] == "Y9"
    assert drawn.rows[boxes["$flatten\\u2.\\fifo.$abc$1"].lane] == "Y11" and below.lane == boxes["$flatten\\u2.\\fifo.$abc$1"].lane + 1
    assert drawn.middle(logic) == (pytest.approx((logic.left + logic.right) / 2), -0.5)


def test_a_full_tile_has_columns_and_none_lies_on_another():
    many = {f"c{number}": _cell("VCC", f"X0Y0/S{number}") for number in range(50)}
    cells = read_layout(json.dumps({"modules": {"top": {"cells": many}}}), "", ROOT).cells
    boxes = plan(cells).boxes
    assert len({(box.lane, round(box.left, 6)) for box in boxes}) == 50 and all(0 <= box.left < box.right < 0.5 for box in boxes)
    assert [cells[box.cell].slot for box in boxes[:3]] == ["S0", "S1", "S2"]
    assert plan(()).boxes == ()


def test_what_a_cell_is_told_as(layout):
    assert place_text(layout.cells[0]) == "d1.n_FF_Q_3\nTRELLIS_FF, at X44 Y9, SLICEA.FF0\nin d1\nsrc/div.v:3"


@pytest.mark.parametrize("name, said", [
    ("d1.n_TRELLIS_FF_Q_3", "d1.n"), ("led_LUT4_F_I0", "led"), ("acc[4]", "acc[4]"), ("led[0]$TRELLIS_IO_OUT", "led[0]"), ("u.a_mux_LUT4_F", "u.a_mux"),
    ("$auto$ff.cc:338:slice$78", "$auto$ff.cc:338:slice$78"), ("_LUT4_F", "_LUT4_F"),
])
def test_the_name_in_the_code(name, said):
    assert plain(name) == said


def test_the_whole_chip_makes_the_plan_as_high_as_the_chip_is(layout):
    drawn = plan(layout.cells, chip_rows=14)
    assert (drawn.first, drawn.height) == (0, 2) and len(drawn.rows) == 14 * (drawn.height + 1)
    assert drawn.rows[0] == "Y0" and drawn.rows[9 * (drawn.height + 1)] == "Y9"
    assert drawn.middle_of_tile(4, 22) == (4.46, -(22 * (drawn.height + 1) + drawn.height / 2))
    assert plan(layout.cells).first == 9  # without an outline, only the rows that are used


def test_the_outline_of_the_chip_is_on_the_lanes_of_its_tiles_behind_the_cells(layout):
    drawn = plan(layout.cells, chip_rows=14)
    tiles = {"logic": ((0, 0), (1, 0), (3, 0)), "memory": ((2, 0), (4, 1))}
    spans = outline_spans(drawn, tiles)
    assert [(span.left, span.right, span.lane, span.kind) for span in spans] == [
        (0, 2, 0, "logic"), (2, 2.92, 0, "memory"), (3, 4, 0, "logic"),
        (0, 2, 1, "logic"), (2, 2.92, 1, "memory"), (3, 4, 1, "logic"),
        (4, 4.92, 3, "memory"), (4, 4.92, 4, "memory"),
    ]


def test_a_chip_of_many_tiles_makes_a_few_spans():
    cells = read_layout(json.dumps({"modules": {"top": {"cells": {"a": _cell("LUT4", "X0Y0/LUT0")}}}}), "", ROOT).cells
    drawn = plan(cells, chip_rows=134)
    everywhere = tuple((x, y) for x in range(166) for y in range(134))  # a GateMate: 22,244 tiles
    spans = outline_spans(drawn, {"logic": everywhere})
    assert len(spans) == 134 * drawn.height
    assert {(span.left, span.right) for span in spans} == {(0, 166)}


def test_what_shows_first_is_where_most_cells_are():
    near = {f"c{n}": _cell("LUT4", f"X{100 + n % 10}Y{20 + n // 10}/LUT0") for n in range(200)}
    pins = {"in": _cell("IO", "X0Y0/IOBA"), "out": _cell("IO", "X3Y90/IOBA")}
    (left, right), (low, high) = plan(read_layout(json.dumps({"modules": {"top": {"cells": near | pins}}}), "", ROOT).cells).busy()
    assert 98 <= left < 100 and 110 < right <= 112
    assert high <= -30 and low >= -90


def test_the_cells_of_a_module_and_the_one_at_a_place():
    layout = read_layout(PLACED, REPORT, ROOT)
    names = lambda cells: sorted(layout.cells[number].name for number in cells)
    assert names(layout.own_of("d1")) == names(layout.of_part("d1")) == ["d1.n_FF_Q_3", "d1.n_LUT_10"]
    assert layout.own_of("u2") == frozenset() and len(layout.of_part("u2")) == 1
    assert names(layout.of_line("src/div.v", 4, "d1")) == ["d1.n_FF_Q_3", "d1.n_LUT_10"] and not layout.of_line("src/div.v", 4, "d2")
    made = plan(layout.cells)
    assert all(made.at(*made.middle(box)) == box for box in made.boxes) and made.at(-50, 50) is None


ECP5 = (  # as nextpnr wrote it, one branch left out
    "X101/Y14/B1;X101/Y14/0_0_Q1->0_0_B1;1;X101/Y14/Q1_SLICE;;1;X101/Y14/Q1;X101/Y14/0_0_Q1_SLICE->0_0_Q1;1;"
    "X101/Y12/V02N0101;X101/Y14/0_0_Q1->0_-2_V02N0101;1;X102/Y12/H02E0100;X101/Y12/0_0_V02N0101->1_0_H02E0100;1;"
    "X102/Y14/V02S0100;X102/Y13/0_-1_H02E0100->0_1_V02S0100;1;X102/Y14/A1;X102/Y14/0_0_V02S0100->0_0_A1;1"
)
GOWIN = "X3Y44/B0;X3Y44/B0/X05;1;X3Y44/X05;X3Y44/X05/Q0;1;X3Y44/Q0;;1;X3Y44/W100;X3Y44/W100/Q0;1;X2Y44/N240;X2Y44/N240/W101;1;X2Y43/D7;X2Y43/D7/N241;1"
SHORT = "X1Y44/Q2;;1;X1Y44/EW10;X1Y44/EW10/Q2;1;X2Y44/A6;X2Y44/A6/E111;1"
OTHER = "X4Y32/CPE.OUT1;;1;X4Y32/IM.P01.Y;X4Y32/IM.P01.Y/IM.P01.D2/INV;1;X6Y32/SB_BIG.P01.D3;X6Y32/SB_BIG.P01.D3/SB_BIG.P01.D3_n;1;X9Y31/CPE.IN8;X9Y31/CPE.IN8/CPE.IN8_int;1"


@pytest.mark.parametrize("routed, start, end, tiles", [
    (ECP5, (101, 14), (102, 14), ((101, 14), (101, 12), (102, 12), (102, 14))),  # not through the side, where the two tiles touch
    (ECP5, (101, 14), (101, 14), ((101, 14),)),
    (GOWIN, (3, 44), (2, 43), ((3, 44), (2, 44), (2, 43))),
    (SHORT, (1, 44), (2, 44), ((1, 44), (2, 44))),
    (OTHER, (4, 32), (9, 31), ((4, 32), (6, 32), (9, 31))),
    (GOWIN, (3, 44), (9, 9), ()),  # it does not go there
    ("", (1, 44), (2, 44), ()),
    ("X1Y44/A;X1Y44/A/B;1;X1Y44/B;X1Y44/B/A;1;X2Y44/C;X2Y44/C/E101;1", (1, 44), (2, 44), ((1, 44), (2, 44))),  # fed by itself
    (GOWIN, (), (), ()),
])
def test_the_tiles_a_wire_passes(routed, start, end, tiles):
    assert way(routed, start, end) == tiles


def test_a_wire_all_over_the_chip_is_followed_in_time_or_not_at_all():
    everywhere = "".join(f"X{x}/Y{y}/A;;1;" for x in range(31) for y in range(32))
    started = time.monotonic()
    assert len(way(everywhere, (0, 0), (30, 31))) >= 62
    assert way(everywhere + "".join(f"X{x}/Y99/A;;1;" for x in range(99)), (0, 0), (30, 31)) == ()
    assert time.monotonic() - started < 2


def test_how_much_of_the_chip_is_taken(layout):
    assert [(use.name, use.taken, use.of, use.share) for use in layout.uses] == [("ODDR", 2, 8, "25 %"), ("Memory blocks", 26, 208, "12 %"), ("Logic", 3, 83640, "< 1 %")]
    assert "Memory blocks: 26 of 208 (12 %)" in layout_text(layout)
    assert read_layout(PLACED, "", ROOT).uses == () == read_layout(PLACED, '{"utilization": {"A": 1}}', ROOT).uses


@pytest.mark.parametrize("routed, start, tiles", [
    (ECP5, (101, 14), ((101, 14), (101, 12), (102, 12), (102, 14), (102, 12), (101, 12), (101, 14))),
    (GOWIN, (3, 44), ((3, 44), (2, 44), (2, 43), (2, 44), (3, 44))),
    (OTHER, (4, 32), ((4, 32), (6, 32), (9, 31), (6, 32), (4, 32))),
    (GOWIN, (9, 9), ()),
    ("X1Y44/A;X1Y44/A/B;1;X1Y44/B;X1Y44/B/A;1;X2Y44/C;X2Y44/C/E101;1", (1, 44), ((1, 44), (2, 44), (1, 44))),  # fed by itself
])
def test_all_the_wires_of_a_cell_as_one_line(routed, start, tiles):
    walked = branches(routed, start)
    assert (walked or (None,))[-1] == (start if tiles else None) and set(walked) == set(tiles)
    assert walked == tiles or walked == tiles[: len(walked)]


def test_the_wires_of_a_cell_are_those_it_drives():
    cells = {"a": _cell("LUT4", "X3Y44/LUT0", drives=7), "b": _cell("LUT4", "X2Y43/LUT1", drives=8)}
    cells["b"]["connections"]["I"] = [7]
    nets = {"n": {"bits": [7], "attributes": {"ROUTING": GOWIN}}, "m": {"bits": [8], "attributes": {}}}
    layout = read_layout(json.dumps({"modules": {"top": {"cells": cells, "netnames": nets}}}), "", ROOT)
    assert set(layout.wires_of(layout.cells[0])) == {(3, 44), (2, 44), (2, 43)} and layout.wires_of(layout.cells[1]) == ()


def _paths(paths: list[tuple], fmax: dict) -> list[str]:
    said = [{"from": start, "to": end, "path": [_step("led_LUT", "logic", delay)]} for start, end, delay in paths]
    clocks = {clock: {"achieved": 1, "constraint": needed} for clock, needed in fmax.items()}
    return [path.said for path in read_layout(PLACED, json.dumps({"critical_paths": said, "fmax": clocks}), ROOT).paths]


def test_of_several_clocks_the_path_nearest_to_its_limit_comes_first():
    slow, fast = "$glbnet$clk$TRELLIS_IO_IN", "pll.fast_IBUF_I_O"
    assert _paths([
        (f"posedge {slow}", "<async>", 6.35), (f"posedge {slow}", f"posedge {slow}", 12), (f"posedge {fast}", f"posedge {fast}", 11),
        ("<async>", f"negedge {fast}", 8), (f"posedge {slow}", f"posedge {fast}", 7), (f"posedge {slow}", f"negedge {slow}", 5),
    ], {slow: 25, fast: 100}) == [
        "pll.fast: 11.00 ns of 10.00 ns", "clk: 12.00 ns of 40.00 ns", "pins to pll.fast, falling: 8.00 ns", "clk to pll.fast: 7.00 ns",
        "clk to pins: 6.35 ns", "clk to clk, falling: 5.00 ns",
    ]


@pytest.mark.parametrize("fmax", [{}, {"clk": 0}])
def test_a_clock_without_a_limit(fmax):
    assert _paths([("posedge clk", "posedge clk", 3), ("posedge other", "posedge other", 4)], fmax) == ["other: 4.00 ns", "clk: 3.00 ns"]


def test_an_agent_reads_every_path(layout):
    said = layout_text(layout)
    assert "Slowest path, clk: 1.75 ns, from a to d1.n_FF_Q_3" in said
    assert said.endswith("Others:\n  slow: 1.00 ns, from a to led_LUT\n  clk to pins: 90.00 ns, from a to pin")


def test_logic_without_a_line_has_that_of_what_it_feeds():
    """The synthesis forgets where logic comes from, but names it after the register or the wire it is for."""
    cells = {
        "u.sum_TRELLIS_FF_Q_5": _cell("TRELLIS_FF", "X1/Y1/SLICEA.FF0", "src/top.v:11.3-12.9"),
        "u.sum_TRELLIS_FF_Q_5_DI_CCU2C_S0_A0_LUT4_Z": _cell("TRELLIS_COMB", "X1/Y1/SLICEA.K0"),
        "u.go_LUT4_F": _cell("LUT4", "X1/Y1/SLICEA.K1"),
        "nobody_LUT4_F": _cell("LUT4", "X1/Y1/SLICEB.K1"),
        "$nextpnr_CCU2C_0": _cell("LUT4", "X1/Y1/SLICEB.K0"),
        "own_LUT4_F": _cell("LUT4", "X1/Y1/SLICEC.K0", "src/top.v:2.1-2.4"),
        "_".join(["a"] * 100_000): _cell("LUT4", "X1/Y1/SLICEC.K1"),
    }
    nets = {"u.go": {"bits": [3], "attributes": {"src": "src/top.v:4.8-4.10"}}, "own": {"bits": [4], "attributes": {"src": "src/top.v:9.1-9.2"}}}
    started = time.monotonic()
    layout = read_layout(json.dumps({"modules": {"top": {"cells": cells, "netnames": nets}}}), "", ROOT)
    assert time.monotonic() - started < 1
    at = {cell.name: ([source.line + 1 for source in cell.sources], cell.feeds) for cell in layout.cells if len(cell.name) < 100}
    assert at == {
        "u.sum_TRELLIS_FF_Q_5": ([11], ""), "u.sum_TRELLIS_FF_Q_5_DI_CCU2C_S0_A0_LUT4_Z": ([11], "u.sum"), "u.go_LUT4_F": ([4], "u.go"),
        "nobody_LUT4_F": ([], ""), "$nextpnr_CCU2C_0": ([], ""), "own_LUT4_F": ([2], ""),
    }
    assert place_text(layout.cells[1]).endswith("for u.sum: src/top.v:11")
    assert len(layout.of_line("src/top.v", 10)) == 2
