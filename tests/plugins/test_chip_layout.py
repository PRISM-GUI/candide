"""What nextpnr says of a placed design: its places, the code and the module of each cell, the slowest path."""

import json
import pathlib

import pytest

from candide.plugins.chip_layout import LayoutError, Source, layout_text, place_text, plain, plan, read_layout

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
]})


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
    assert "d1: 1 + 1" in said and "Slowest path: 1.75 ns" in said and "1.25 ns routing: d1.n[4]  src/div.v:3" in said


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
