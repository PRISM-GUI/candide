"""The block diagram: what is drawn of a module, going in and out of the modules, and to their code."""

import dataclasses
import json

import pytest

from candide.plugins.hdl_blocks import read_design
from candide.plugins.hdl_netlist import BlocksError, Box, Module, Port, Wire
from candide.core.soc import Memory, Peripheral, Register, Soc
from candide.ui.blocks_drawing import Drawing, drawing
from candide.ui.blocks_tab import BlockDiagram
from candide.ui.soc_drawing import soc_drawing
from plugins.test_hdl_blocks import COUNTER, DIVIDER, PARAMETERS, TOP


def _design():
    return read_design(json.dumps({"modules": {"counter_Brtl": COUNTER, PARAMETERS: DIVIDER, "top": TOP}}).encode(), "vhdl")


class FakeDiagram:
    def __init__(self):
        self.cards, self.links, self.fits, self.chosen, self.wire, self.lit = [], [], 0, None, None, []

    def __getattr__(self, name):
        return lambda *_args, **_options: None

    def clear(self):
        self.cards, self.links = [], []

    def add(self, **card):
        self.cards.append(card)
        return len(self.cards) + 100

    def connect(self, source, target, label="", **_options):
        self.links.append((source - 101, target - 101, label))
        return len(self.links)

    def fit(self):
        self.fits += 1

    def selected_card(self):
        return self.chosen

    def selected_link(self):
        return self.wire

    def on_link_click(self, callback):
        self.click = callback

    def select(self, card):
        self.lit.append(self.cards[card - 101]["title"])


class Reader:
    """An FPGA project's design, as its plugin gives it."""

    def __init__(self):
        self.found, self.told, self.asked = _design(), [], []

    def design(self, run_code=False):
        self.asked.append(run_code)
        if isinstance(self.found, Exception):
            raise self.found
        return self.found

    def observe(self, callback):
        self.told.append(callback)
        return lambda: self.told.remove(callback)


@pytest.fixture
def shown():
    reader, opened, said = Reader(), [], []
    diagram = BlockDiagram(FakeDiagram(), reader_of=lambda: reader, open_at=lambda path, line: opened.append((path, line)),
                           say=lambda path, note: said.append((path, note)), spawn=lambda work: work(), post=lambda call: call())
    diagram.reader, diagram.opened, diagram.said = reader, opened, said
    diagram.show()
    return diagram


def _names(diagram):
    return [card["title"] for card in diagram.board.cards]


def _card(diagram, name):
    return 101 + _names(diagram).index(name)


def test_a_module_is_drawn_with_its_boxes_and_their_wires(shown):
    assert _names(shown) == ["led [4]", "number", "slow", "logic"]
    number = shown.board.cards[1]
    assert (number["subtitle"], number["lines"]) == ("counter", ["in  clk", "in  enable", "out count [8]"])
    assert (2, 1, "tick") in shown.board.links
    assert shown.said[-1][0] == "top"


def test_double_click_goes_in_and_back_comes_out(shown):
    shown.activated(_card(shown, "number"))
    assert shown.said[-1][0] == "top \u203a number (counter)"
    assert "logic" in _names(shown)
    shown.back()
    assert shown.said[-1][0] == "top"
    shown.back()
    assert shown.said[-1][0] == "top"


def test_double_click_on_logic_shows_its_schematic(shown):
    shown.activated(_card(shown, "logic"))
    assert shown.said[-1][0] == "top \u203a logic"
    assert _names(shown) == ["choice", "count[7:4]", "led [4]"]
    assert shown.board.cards[0]["lines"] == ["in  otherwise [4]", "in  if chosen = 0", "in  chosen by = reset"]
    shown.activated(_card(shown, "choice"))
    assert shown.opened == [("a.vhd", 15)]
    shown.board.chosen = _card(shown, "count[7:4]")
    assert shown.signals() == (["count"], ())  # of the module the logic is in
    shown.back()
    assert shown.said[-1][0] == "top"


def test_the_chosen_boxes_code_opens(shown):
    shown.code()
    assert (shown.opened, "Choose a box" in shown.said[-1][1]) == ([], True)
    shown.board.chosen = _card(shown, "slow")
    shown.code()
    assert shown.opened == [("a.vhd", 13)]


def test_a_clicked_wire_says_what_it_carries_and_gives_its_signals(shown):
    link = 1 + [label for _, _, label in shown.board.links].index("tick")
    shown.board.click(link)
    assert shown.said[-1][1] == "tick: from slow to number"
    assert shown.signals() == ([], ())
    shown.board.wire = link
    assert shown.signals() == (["tick"], ())
    shown.board.wire, shown.board.chosen = None, _card(shown, "led [4]")
    assert shown.signals() == (["led"], ())
    shown.activated(_card(shown, "number"))
    assert shown.signals()[1] == ("number",)


def test_a_line_of_code_leads_to_its_box(shown):
    shown.show_code("a.vhd", 13)
    assert (shown.said[-1][0], shown.board.lit[-1]) == ("top", "slow")
    shown.show_code("a.vhd", 90)  # the last box that starts above it
    assert shown.board.lit[-1] == "logic"
    shown.show_code("b.vhd", 3)
    assert "No box comes from line 4 of b.vhd" in shown.said[-1][1]


def test_the_box_of_a_line_shows_once_the_design_is_read(shown):
    shown.leave()
    shown.show_code("a.vhd", 13)
    assert shown.board.lit[-1] == "slow"


def test_a_changed_source_is_read_again_where_one_was(shown):
    shown.activated(_card(shown, "number"))
    fits = shown.board.fits
    (told,) = shown.reader.told
    told()
    assert (shown.said[-1][0], shown.board.fits) == ("top \u203a number (counter)", fits)


def test_the_projects_code_runs_only_when_the_user_asks(shown):
    shown.reader.told[0]()
    assert shown.reader.asked == [True, False]
    shown.show()
    shown.reader.told[0]()
    assert shown.reader.asked == [True, False, True, False]


def test_a_module_that_is_gone_leads_to_the_one_around_it(shown):
    shown.activated(_card(shown, "number"))
    only = _design()
    shown.reader.found = type(only)("top", {"top": Module("top", (), (), (), ())})
    shown.reader.told[0]()
    assert shown.said[-1][0] == "top"


def test_an_error_is_said_and_the_last_drawing_stays(shown):
    shown.reader.found = BlocksError("a.vhd:3: no")
    shown.reader.told[0]()
    assert "a.vhd:3: no" in shown.said[-1][1]
    assert len(shown.board.cards) == 4


def test_its_closed_tab_reads_no_more(shown):
    shown.leave()
    assert shown.reader.told == []


def test_many_ports_and_boxes_are_cut_and_it_is_said():
    ports = tuple(Port(f"p{n}", "in", 1) for n in range(40))
    boxes = tuple(Box(f"b{n}", "module", "leaf", "leaf", ports) for n in range(300))
    drawn = drawing(Module("top", (), boxes, (Wire(0, 299, ("a",)), Wire(0, 1, ("a", "b", "c", "d"))), ()))
    assert drawn.shown[-1] == 299  # what is wired to the first ones comes before what is not
    assert isinstance(drawn, Drawing)
    assert (len(drawn.cards), len(drawn.cards[0].lines), drawn.cards[0].lines[-1]) == (200, 13, "+28 more")
    assert drawn.links == ((0, 199, "a"), (0, 1, "a, b, +2"))
    assert "200 of 300 boxes" in drawn.note


def _chain(count):
    """b0 -> b1 -> b2..., each wire with a name of its own."""
    boxes = tuple(Box(f"b{n}", "module", "leaf", "leaf") for n in range(count))
    return Module("top", (), boxes, tuple(Wire(n, n + 1, (f"w{n}_",)) for n in range(count - 1)), ())


def _drawn(module, **options):
    return [module.boxes[box].name for box in drawing(module, **options).shown]


def test_a_filter_shows_what_has_the_letters_and_what_is_beside_it():
    module = _chain(300)
    assert _drawn(module, words="B250") == ["b249", "b250", "b251"]
    assert _drawn(module, words="w7_") == ["b6", "b7", "b8", "b9"]
    assert len(_drawn(module, words="leaf")) == 200
    assert _drawn(module, words="nowhere") == [] and "nothing here is named nowhere" in drawing(module, words="nowhere").note


def test_the_box_looked_for_is_among_those_drawn():
    names = _drawn(_chain(300), around="b290")
    assert len(names) == 200 and "b290" in names and "b0" not in names


def test_a_filter_ends_where_the_user_goes_elsewhere(shown):
    shown.filter("tick")
    assert _names(shown) == ["number", "slow", "logic"] and "3 of 4 boxes" in shown.said[-1][1]
    shown.activated(_card(shown, "number"))
    assert shown.words == "" and "logic" in _names(shown)


SYSTEM = Soc(
    "vexriscv minimal", 27_000_000, (Memory("rom", 0, 65536, True), Memory("csr", 0xF0000000, 65536, False)),
    (Peripheral("number", "Counter", 0xF0000000, (Register("value", 0xF0000000, 1, True), Register("enable", 0xF0000004, 1, False)), 2),
     Peripheral("timer0", "Timer", 0xF0000800, (), None)),
)


def test_a_system_is_a_processor_and_what_its_addresses_reach(shown):
    drawn, boxes = soc_drawing(SYSTEM, _design().modules[_design().top])
    assert [(card.title, card.subtitle) for card in drawn.cards] == [
        ("vexriscv minimal", "27 MHz"), ("rom", "64 KB"), ("registers", "of the peripherals"), ("number", "Counter"), ("timer0", "Timer"),
    ]
    assert drawn.links == ((0, 1, "0x00000000"), (0, 2, ""), (2, 3, "0xf0000000"), (2, 4, "0xf0000800"))
    assert drawn.cards[3].lines == ("interrupt 2", "r  value", "rw enable")
    assert boxes == {3: "number"}
    assert [card.title for card in soc_drawing(SYSTEM, _design().modules[_design().top], "enable")[0].cards][-1] == "number"


def test_a_design_with_a_system_shows_it_first_and_leads_to_its_modules(shown):
    shown.reader.found = dataclasses.replace(_design(), soc=SYSTEM)
    shown.show()
    assert shown.said[-1][0] == "top: the system" and "timer0" in _names(shown)
    shown.activated(_card(shown, "number"))
    assert shown.said[-1][0] == "top \u203a number (counter)"
    shown.back()
    assert shown.said[-1][0] == "top: the system"
    shown.show_system(False)
    assert shown.said[-1][0] == "top" and "slow" in _names(shown)
    shown.show_system(True)
    shown.show_code("a.vhd", 13)  # code of the top module is not in the system
    assert (shown.said[-1][0], shown.board.lit[-1]) == ("top", "slow")
