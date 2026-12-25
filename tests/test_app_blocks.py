"""The window on an FPGA project: its block diagram. The tools that read the design are fake ones."""

import json
import os

import prism
import pytest

from candide.app import build_window
from candide.core import fpga_tools
from candide.core.core import open_workspace
from candide.core.trust import Trust
from candide.ui.blocks_tab import BLOCKS_KEY
from conftest import write_program
from plugins.test_hdl_blocks import COUNTER, DIVIDER, PARAMETERS, TOP

YOSYS = "import pathlib\npathlib.Path('build/blocks/design.json').write_text(pathlib.Path('../netlist.json').read_text())\n"


@pytest.fixture
def window(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    write_program(bin, "ghdl", "")
    write_program(bin, "yosys", YOSYS)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    (tmp_path / "netlist.json").write_text(json.dumps({"modules": {"counter_Brtl": COUNTER, PARAMETERS: DIVIDER, "top": TOP}}))
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.vhd").write_text("entity top is\nend entity;\n" + "-- a line\n" * 20)
    (root / "fpga.toml").write_text('top = "top"\nsources = ["*.vhd"]\n')
    Trust().trust(root)
    window = build_window(open_workspace(root))
    try:
        with prism.headless(window, timeout=60) as app:
            window.app = app
            yield window
    finally:
        window.close()


def test_the_diagram_goes_in_and_out_and_leads_to_the_code(window):
    window._post(window._blocks.show)
    window.app.wait_until(lambda: len(window.bl_diagram.cards()) == 4, 20)
    assert (window.current_file.value, window.bl_path.value) == (BLOCKS_KEY, "top")
    assert window.bl_note.value == "not drawn: clk, reset"
    number = window.bl_diagram.cards()[1]
    window._post(lambda: window._blocks.diagram.activated(number))
    window.app.wait_until(lambda: window.bl_path.value == "top \u203a number (counter)", 20)
    window._post(window._blocks.diagram.back)
    window.app.wait_until(lambda: window.bl_path.value == "top", 20)
    window.bl_filter.value = "tick"
    window.app.wait_until(lambda: "3 of 4 boxes" in window.bl_note.value, 20)
    window.bl_filter.value = ""
    window.app.wait_until(lambda: len(window.bl_diagram.cards()) == 4, 20)
    logic = window.bl_diagram.cards()[3]
    window._post(lambda: window._blocks.diagram.activated(logic))
    window.app.wait_until(lambda: window.bl_path.value == "top \u203a logic", 20)
    choice = window.bl_diagram.cards()[0]
    window._post(lambda: window._blocks.diagram.activated(choice))
    window.app.wait_until(lambda: window.current_file.value == "a.vhd", 20)


def test_a_closed_tab_reads_no_more(window):
    window._post(window._blocks.show)
    window.app.wait_until(lambda: len(window.bl_diagram.cards()) == 4, 20)
    window._post(lambda: window.open_files.erase(window.open_files.to_list().index(BLOCKS_KEY)))
    window.app.wait_until(lambda: window._blocks.diagram._unsubscribe is None, 20)


def test_a_line_of_the_code_shows_its_box_and_a_port_asks_for_waves(window):
    window._post(lambda: window._open("a.vhd"))
    window.app.wait_until(lambda: window.current_path == "a.vhd", 10)
    assert "Show in Block Diagram" in window._editor_menu_items()
    window._post(lambda: (window._documents["a.vhd"].set_caret(13, 0), window._editor_menu_choice("Show in Block Diagram")))
    window.app.wait_until(lambda: window.bl_diagram.selected_card() is not None, 20)
    assert window.current_file.value == BLOCKS_KEY
    assert window._blocks.diagram._boxes[window.bl_diagram.selected_card()].name == "slow"
    window._post(window._blocks._show_in_waves)
    window.app.wait_until(lambda: "Choose a wire or a port" in window.bl_note.value, 5)
    led = window.bl_diagram.cards()[0]
    window._post(lambda: (window.bl_diagram.select(led), window._blocks._show_in_waves()))
    window.app.wait_until(lambda: "Nothing was simulated yet" in window.status.value, 5)


def test_a_box_asks_for_its_cells_on_the_chip_and_a_module_is_shown_by_its_names(window):
    asked = []
    window._chip.show_part = lambda part, code, whole: asked.append((part, code, whole))
    window._post(lambda: window._blocks.show_part("number"))
    window.app.wait_until(lambda: window.bl_diagram.selected_card() is not None, 20)
    window._post(lambda: window._blocks._menu.chosen("Show on the Chip"))
    window.app.wait_until(lambda: asked == [("number", None, True)], 5)
    window._post(lambda: window._blocks.show_part("nobody"))
    window.app.wait_until(lambda: window.bl_note.value == "The design has no nobody", 5)
    window._post(lambda: window._blocks.show_part(""))
    window.app.wait_until(lambda: window._blocks.diagram._boxes.get(window.bl_diagram.selected_card()).name == "logic", 5)
    window._post(lambda: window._blocks._menu.chosen("Show on the Chip"))
    window.app.wait_until(lambda: asked[1:] == [("", None, False)], 5)


def test_without_yosys_a_button_leads_to_what_gets_it(window, monkeypatch):
    find = fpga_tools.program
    monkeypatch.setattr(fpga_tools, "program", lambda name, root: None if name == "yosys" else find(name, root))
    window._post(window._blocks.show)
    window.app.wait_until(lambda: window.bl_needs_tool.value, 20)
    assert "yosys is not installed" in window.bl_note.value
    window.bl_setup.value += 1
    window.app.wait_until(lambda: window.su_popup.open, 20)
    monkeypatch.setattr(fpga_tools, "program", find)
    window._post(window._blocks.show)
    window.app.wait_until(lambda: not window.bl_needs_tool.value and len(window.bl_diagram.cards()) == 4, 20)
