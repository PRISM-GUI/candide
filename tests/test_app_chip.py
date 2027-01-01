"""The window on an FPGA project that was built for a board: its cells on the chip."""

import json
import os
import threading
import time
from types import SimpleNamespace

import prism
import pytest

from candide.app import build_window
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.plugins.chip_outline import colour_of
from candide.ui.chip_tab import CHIP_KEY, drawn, path_line
from conftest import write_program
from plugins.test_chip_changes import _was
from plugins.test_chip_layout import PLACED, REPORT

# The whole chip behind the placed design: 60 rows of 100 tiles of logic, a block of memory and a pin.
OUTLINE = json.dumps({"tiles": {
    "logic": [[x, y] for y in range(60) for x in range(100)],
    "memory": [[4, 22]],
    "pins": [[0, 30]],
}})
OUTLINE_TOOL = f"""
import os, pathlib
pathlib.Path(os.environ["CANDIDE_CHIP_OUTLINE"]).write_text({OUTLINE!r})
"""


@pytest.fixture
def root(tmp_path, monkeypatch):
    root = tmp_path / "project"
    made = root / "build" / "board" / "ulx3s"
    made.mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src" / "div.v").write_text("module div(input clk);\n" + "  // a line\n" * 9 + "endmodule\n")
    (root / "src" / "top.v").write_text("module top(input clk);\n  div d1(.clk(clk));\nendmodule\n")
    (root / "fpga.toml").write_text('top = "top"\nsources = ["src/*.v"]\nboard = "ulx3s"\nchip = "85F"\npins = "p.lpf"\n')
    (made / "top.pnr.json").write_text(PLACED)
    (made / "report.json").write_text(REPORT)
    Trust().trust(root)
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "nextpnr-ecp5", "raise SystemExit(1)")  # never the one of this machine
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    return root


@pytest.fixture
def window(root):
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


@pytest.fixture
def outlined(root, tmp_path):
    """nextpnr, writing the whole chip instead of what the placed design can tell."""
    write_program(tmp_path / "bin", "nextpnr-ecp5", OUTLINE_TOOL)
    return json.loads(OUTLINE)


def _shown(window, whole=False):
    window._post(window._chip.show)
    window.app.wait_until(lambda: window._chip._drawn is not None and (window._chip._drawn.outline is not None or not whole), 20)
    done = threading.Event()  # the window fills the tables after the drawing, in the same call
    window._post(done.set)
    assert done.wait(20)


def test_the_cells_the_modules_and_the_slowest_path_show(window):
    _shown(window)
    assert window.current_file.value == CHIP_KEY
    assert window.ch_title.value == "5 cells, slowest path 1.75 ns" and window.ch_note.value == ""
    assert window.ch_parts_source.cells == [("", "d1", "1", "1", ""), ("", "top, its own", "1", "0", ""), ("", "d2", "0", "1", ""), ("", "u2.fifo", "1", "0", "")]
    assert window.ch_parts_source.cell_fill(2, 0) == window._chip._drawn.colours["d2"] and window.ch_parts_source.cell_fill(2, 1) is None
    assert window.ch_steps_source.cells == [("1.25", "wire d1.n[4]", "src/div.v:3"), ("0.50", "into register d1.n_FF_Q_3", "src/div.v:3")]
    assert window.ch_uses_source.cells[1] == ("Memory blocks", "26", "208", "12 %", "")
    assert window.ch_plot.x_range == (43, 47)
    assert window.ch_plot.series_len(0) == 2
    window.ch_path.value = False
    window.app.wait_until(lambda: window.ch_plot.series_len(0) == 0, 5)


def test_a_module_and_a_step_are_lit_and_a_step_opens_its_code(window):
    _shown(window)
    names = lambda: sorted(window._chip._drawn.layout.cells[number].name for number in window._chip._lit or ())
    window._post(lambda: window._chip._part_chosen([0]))
    window.app.wait_until(lambda: window.ch_title.value == "d1: 2 cells", 5)
    assert names() == ["d1.n_FF_Q_3", "d1.n_LUT_10"]
    window._post(lambda: window._chip._step_chosen([1]))
    window.app.wait_until(lambda: names() == ["d1.n_FF_Q_3"], 5)
    window._post(lambda: window._chip._light(None, ""))
    window.app.wait_until(lambda: window._chip._lit is None, 5)
    window._post(lambda: window._chip._step_opened(0))
    window.app.wait_until(lambda: window.current_file.value == "src/div.v", 20)
    assert window._caret_location().range.start.line == 2


def test_the_paths_of_other_clocks_and_to_the_pins_are_chosen(window):
    _shown(window)
    assert window.ch_has_paths.value and window.ch_which.options == ["clk: 1.75 ns", "slow: 1.00 ns", "clk to pins: 90.00 ns"]
    window.ch_which.value = "slow: 1.00 ns"
    window.app.wait_until(lambda: window.ch_steps_source.cells == [("1.00", "logic of led_LUT", "")], 5)
    assert window.ch_title.value == "5 cells, slowest path 1.75 ns" and window.ch_plot.x_range == (42, 48)
    window._post(lambda: window._chip._step_chosen([0]))
    window.app.wait_until(lambda: window.ch_title.value == "logic, 1.00 ns, to led_LUT", 5)


def test_a_line_of_code_shows_its_cells(window):
    window._post(lambda: window._open("src/div.v"))
    window.app.wait_until(lambda: window.current_path == "src/div.v", 10)
    assert "Show on the Chip" in window._editor_menu_items()
    window._post(lambda: (window._documents["src/div.v"].set_caret(4, 0), window._editor_menu_choice("Show on the Chip")))
    window.app.wait_until(lambda: window.ch_title.value == "src/div.v:5: 2 cells", 20)
    window._post(lambda: window._chip.show_code("src/div.v", 0))
    window.app.wait_until(lambda: "No cell comes from line 1" in window.ch_note.value, 20)


def test_a_new_build_shows_and_a_change_says_the_picture_is_old(window, root):
    _shown(window)
    later = time.time() + 60
    os.utime(root / "src" / "div.v", (later, later))
    window._post(window.core.chip.changed)
    window.app.wait_until(lambda: window.ch_note.value.startswith("The code changed"), 20)
    placed = root / "build" / "board" / "ulx3s" / "top.pnr.json"
    placed.write_text(PLACED.replace('"led_LUT"', '"other_LUT"'))
    os.utime(placed, (later + 5, later + 5))
    window._post(window.core.chip.changed)
    window.app.wait_until(lambda: any(cell.name == "other_LUT" for cell in window._chip._drawn.layout.cells) and not window.ch_note.value, 20)
    window._post(lambda: window.open_files.erase(window.open_files.to_list().index(CHIP_KEY)))
    window.app.wait_until(lambda: window._chip._unsubscribe is None, 20)


def test_what_the_last_build_changed_shows(window, root):
    made = root / "build" / "board" / "ulx3s"
    was_placed, was_report = _was()
    (made / "top.pnr.before.json").write_text(was_placed)
    (made / "report.before.json").write_text(was_report)
    _shown(window)
    assert [(module, change) for _colour, module, _logic, _registers, change in window.ch_parts_source.cells] == [
        ("d1", "+1"), ("top, its own", ""), ("d2", ""), ("u2.fifo", "+1"), ("old", "-3")]
    assert ("Logic", "3", "83640", "< 1 %", "-4") in window.ch_uses_source.cells
    assert window.ch_title.value == "5 cells, slowest path 1.75 ns, 2.50 before"
    assert "Since the build before:" in window.core.commands.run("fpga.chip")
    window._post(lambda: window._chip._part_chosen([4]))  # it has no cell any more: nothing is lit
    window.app.wait_until(lambda: window._chip._lit is None, 5)


def test_before_a_build_it_says_what_to_do(window, root):
    (root / "build" / "board" / "ulx3s" / "top.pnr.json").unlink()
    window._post(window._chip.show)
    window.app.wait_until(lambda: window.ch_note.value.startswith("Nothing was placed on the chip yet"), 20)


def test_an_agent_reads_the_same(window):
    said = window.core.commands.run("fpga.chip")
    assert "d1: 1 + 1" in said and "Slowest path, clk: 1.75 ns" in said and "The code changed" not in said


def test_the_path_goes_through_the_middle_of_its_cells(window):
    _shown(window)
    shown = window._chip._drawn
    xs, ys = path_line(shown, shown.layout.path)
    assert len(xs) == len(ys) == 2 and 44 < xs[0] < xs[1] < 45 and ys == [-((9 - shown.plan.first) * (shown.plan.height + 1) + 0.5)] * 2
    assert drawn(shown.layout).colours["d1"] != shown.colours["d2"]


def test_a_module_lights_its_cells_and_a_cell_goes_back_to_its_box(window):
    window._post(lambda: window._chip.show_part("d1", None, whole=True))
    window.app.wait_until(lambda: window.ch_title.value == "d1: 2 cells", 20)
    window._post(lambda: window._chip.show_part("d1", ("src/div.v", 4), whole=False))
    window.app.wait_until(lambda: window.ch_title.value == "d1 src/div.v:5: 2 cells", 20)
    window._post(lambda: window._chip.show_part("gone", None, whole=True))
    window.app.wait_until(lambda: window.ch_note.value.startswith("No cell of the chip is from gone"), 20)
    asked = []
    window._blocks.show_part = asked.append
    assert "Show in Block Diagram" not in window._chip._offered()
    window._post(lambda: window._chip._choose(next(iter(window._chip._drawn.layout.own_of("d1")))))
    window.app.wait_until(lambda: "Show in Block Diagram" in window._chip._offered(), 5)
    window._post(lambda: window._chip._acts()["Show in Block Diagram"]())
    window.app.wait_until(lambda: asked == ["d1"], 5)
    window._post(lambda: window._chip._acts()["Light Its Module"]())
    window.app.wait_until(lambda: window.ch_title.value == "d1: 2 cells", 5)


def test_a_chosen_cell_shows_the_wires_it_drives_in_a_colour_of_the_theme(window, root):
    placed = json.loads(PLACED)
    placed["modules"]["top"]["netnames"]["d2.tick"]["attributes"] = {"ROUTING": "X45Y9/A;;1;X45Y9/B;X45Y9/B/A;1;X44Y9/C;X44Y9/C/X;1"}
    (root / "build" / "board" / "ulx3s" / "top.pnr.json").write_text(json.dumps(placed))
    _shown(window)
    cell = next(number for number, each in enumerate(window._chip._drawn.layout.cells) if each.part == "d2")
    window._post(lambda: window._chip._choose(cell))
    window.app.wait_until(lambda: window.ch_plot.series_len(1) >= 2, 5)
    window._post(lambda: window._set_light(not window.light))
    window._post(window._chip._all)
    window.app.wait_until(lambda: window.ch_plot.series_len(1) == 0, 5)
    assert window._chip._chosen is None


def test_the_whole_chip_stands_behind_the_cells(window, outlined):
    _shown(window, whole=True)
    shown = window._chip._drawn
    assert shown.outline.height == 60
    assert shown.plan.first == 0 and len(shown.plan.rows) == 60 * (shown.plan.height + 1)
    assert window.ch_plot.x_range == (43, 47)  # the view still opens on what is used
    assert window.ch_title.value == "5 cells, slowest path 1.75 ns"
    first = 22 * (shown.plan.height + 1)
    memory = [(span.left, span.right, span.lane) for span in shown.spans if span.kind == "memory"]
    assert memory == [(4, 4.92, lane) for lane in range(first, first + shown.plan.height)]  # on the lanes of its row of tiles
    assert (0, 0.92, 30 * (shown.plan.height + 1)) in [(span.left, span.right, span.lane) for span in shown.spans if span.kind == "pins"]
    assert len(shown.spans) < len(outlined["tiles"]["logic"])  # the tiles of logic that touch are one span


def test_a_click_on_an_empty_tile_says_what_it_holds(window, outlined):
    _shown(window, whole=True)
    shown = window._chip._drawn
    span = next(span for span in shown.spans if span.kind == "memory")
    window._post(lambda: window._chip._clicked(SimpleNamespace(index=shown.spans.index(span), lane=span.lane)))
    window.app.wait_until(lambda: window.ch_title.value == "X4 Y22: an empty block of memory", 5)


def test_a_click_on_a_cell_is_still_the_cell(window, outlined):
    _shown(window, whole=True)
    shown = window._chip._drawn
    window._post(lambda: window._chip._clicked(SimpleNamespace(index=len(shown.spans), lane=0)))
    window.app.wait_until(lambda: window._chip._chosen is not None, 5)
    cell = shown.layout.cells[shown.plan.boxes[0].cell]
    assert window._chip._chosen == shown.plan.boxes[0].cell and window.ch_title.value.startswith(cell.name)


def test_the_rows_of_what_is_used_have_the_colour_of_their_kind(window, outlined):
    _shown(window, whole=True)
    fills = lambda: [window.ch_uses_source.cell_fill(row, 0) for row in range(len(window.ch_uses_source.cells))]
    wanted = lambda light: [colour_of(kind, light) for kind in ("other", "memory", "logic")]  # ODDR, the blocks of memory, the logic
    before = window.light
    assert fills() == wanted(before) != wanted(not before)
    window._post(lambda: window._set_light(not before))
    window.app.wait_until(lambda: fills() == wanted(not before), 5)
