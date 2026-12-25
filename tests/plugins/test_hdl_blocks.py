"""A design's modules as boxes and wires, from the netlist Yosys writes."""

import json

import pytest

from candide.plugins.hdl_blocks import BlocksError, blocks_text, read_design, signal_name


def _module(ports, cells=(), nets=(), **attributes):
    return {
        "attributes": attributes,
        "ports": {name: {"direction": direction, "bits": bits} for name, direction, bits in ports},
        "cells": {name: cell for name, cell in cells},
        "netnames": {name: {"hide_name": int(name.startswith("$")), "bits": bits} for name, bits in nets},
    }


def _cell(type, connections, src="", inputs=(), known=True):
    directions = {name: "input" if name in inputs else "output" for name in connections}
    cell = {"type": type, "attributes": {"src": src} if src else {}, "connections": connections}
    return {**cell, "port_directions": directions} if known else cell


COUNT = [12, 13, 14, 15, 8, 9, 10, 11]
COUNTER = _module(
    [("clk", "input", [2]), ("enable", "input", [4]), ("count", "output", [5, 6])],
    [
        ("$add", _cell("$add", {"A": [5, 6], "B": ["1"], "Y": [7, 8]}, "a.vhd:9.1", inputs="AB")),
        ("$ff", _cell("$dff", {"CLK": [2], "D": [7, 8], "Q": [5, 6]}, "a.vhd:9.2", inputs=("CLK", "D"))),
    ],
    [("clk", [2]), ("enable", [4]), ("n9", [5, 6]), ("v", [5, 6]), ("count", [5, 6])],
    src="v.v:1.1-3.10",
    hdlname="counter_Brtl",
)
DIVIDER = _module([("clk", "input", [2]), ("tick", "output", [3])], src="b.v:3.1-9.10", hdlname="divider")
PARAMETERS = "$paramod\\divider\\N=s32'00000000000000000000000000000110"
TOP = _module(
    [("clk", "input", [2]), ("reset", "input", [3]), ("led", "output", [4, 5, 6, 7])],
    [
        ("$mux", _cell("$mux", {"A": [8, 9, 10, 11], "B": ["0"] * 4, "S": [3], "Y": [4, 5, 6, 7]}, "a.vhd:16.27", inputs="ABS")),
        ("number", _cell("counter_Brtl", {"clk": [2], "count": COUNT, "enable": [16]}, "a.vhd:15.2", inputs=("clk", "enable"))),
        ("slow", _cell(PARAMETERS, {"clk": [2], "tick": [16]}, "a.vhd:14.2", inputs=("clk",))),
    ],
    [("clk", [2]), ("count", COUNT), ("led", [4, 5, 6, 7]), ("n3", [8, 9, 10, 11]), ("n5", [4, 5, 6, 7]), ("tick", [16])],
    top="00000000000000000000000000000001",
)


def _design(**modules):
    return read_design(json.dumps({"modules": modules}).encode())


@pytest.fixture
def design():
    return read_design(json.dumps({"modules": {"counter_Brtl": COUNTER, PARAMETERS: DIVIDER, "top": TOP}}).encode(), "vhdl")


def _wires(module):
    return [(module.boxes[wire.source].name, module.boxes[wire.target].name, wire.names) for wire in module.wires]


def test_the_top_module_shows_what_is_in_it(design):
    top = design.modules[design.top]
    assert design.top == "top"
    assert [(box.name, box.kind, box.title) for box in top.boxes] == [
        ("led", "output", "led [4]"),
        ("number", "module", "counter"),
        ("slow", "module", "divider"),
        ("logic", "logic", ""),
    ]


def test_a_box_leads_to_its_module_and_to_its_line(design):
    number = next(box for box in design.modules["top"].boxes if box.name == "number")
    assert (number.module, number.path, number.line) == ("counter_Brtl", "a.vhd", 14)
    assert [(port.name, port.direction, port.width) for port in number.ports] == [("clk", "in", 1), ("count", "out", 8), ("enable", "in", 1)]


def test_the_wires_have_their_names_and_widths(design):
    assert _wires(design.modules["top"]) == [
        ("number", "logic", ("count[7:4]",)),
        ("slow", "number", ("tick",)),
        ("logic", "led", ("led [4]",)),
    ]


def test_clock_and_reset_are_on_the_boxes_and_not_drawn(design):
    top = design.modules["top"]
    assert top.everywhere == ("clk", "reset")
    assert "clk" in [port.name for port in top.boxes[1].ports]


def test_a_clock_is_known_by_what_it_drives(design):
    """Its name says nothing, the register of the module below does."""
    inner = _module([("x", "input", [2]), ("d", "input", [3])], [("$ff", _cell("$dff", {"CLK": [2], "D": [3], "Q": [4]}, inputs=("CLK", "D")))])
    outer = _module([("beat", "input", [2]), ("d", "input", [3])], [("one", _cell("inner", {"x": [2], "d": [3]}, inputs="xd"))], [("beat", [2]), ("d", [3])])
    top = _design(inner=inner, outer={**outer, "attributes": {"top": "1"}}).modules["outer"]
    assert top.everywhere == ("beat",)
    assert _wires(top) == [("d", "one", ("d",))]


def test_the_registers_of_the_logic_are_named(design):
    counter = design.modules["counter_Brtl"]
    logic = next(box for box in counter.boxes if box.kind == "logic")
    assert logic.registers == ("count [2]",)
    assert (logic.path, logic.line) == ("a.vhd", 8)
    assert counter.title == "counter"


def test_logic_that_is_not_wired_together_stays_apart():
    gate = lambda a, y: _cell("$not", {"A": [a], "Y": [y]}, inputs="A")
    top = _module([("a", "input", [2]), ("y", "output", [3]), ("z", "output", [4])], [("$1", gate(2, 3)), ("$2", gate(2, 4))], top="1")
    assert [box.kind for box in _design(top=top).modules["top"].boxes].count("logic") == 2


def test_much_logic_is_one_box():
    gates = [(f"${n}", _cell("$not", {"A": [2], "Y": [10 + n]}, inputs="A")) for n in range(40)]
    top = _module([("a", "input", [2]), ("y", "output", list(range(10, 50)))], gates, top="1")
    assert [box.kind for box in _design(top=top).modules["top"].boxes].count("logic") == 1


def test_a_block_of_the_chip_has_no_directions_and_still_has_its_wires():
    pll = _cell("EHXPLLL", {"CLKI": [2], "LOCK": [3]}, known=False)
    use = _cell("leaf", {"go": [3]}, inputs=("go",))
    top = _module([("clk", "input", [2])], [("pll", pll), ("use", use)], [("clk", [2]), ("locked", [3])], top="1")
    module = _design(top=top, leaf=_module([("go", "input", [2])])).modules["top"]
    assert [(box.name, box.kind, box.title) for box in module.boxes] == [("use", "module", "leaf"), ("pll", "outside", "EHXPLLL")]
    assert _wires(module) == [("pll", "use", ("locked",))]
    assert list(map(str, module.boxes[1].ports)) == ["CLKI = clk", "LOCK"]
    assert [port.direction for port in module.boxes[1].ports] == ["in", "out"]


def test_a_clock_made_inside_is_on_the_boxes_too():
    pll = _cell("EHXPLLL", {"CLKI": [2], "CLKO": [3]}, known=False)
    use = _cell("leaf", {"clk": [3]}, inputs=("clk",))
    leaf = _module([("clk", "input", [2])], [("$ff", _cell("$dff", {"CLK": [2], "D": [3], "Q": [3]}, inputs=("CLK", "D")))])
    top = _module([("clk", "input", [2])], [("pll", pll), ("use", use)], [("clk", [2]), ("fast", [3])], top="1")
    module = _design(top=top, leaf=leaf).modules["top"]
    assert (module.wires, module.everywhere) == ((), ("clk", "fast"))
    assert [str(port) for box in module.boxes for port in box.ports] == ["clk = fast", "CLKI = clk", "CLKO = fast"]


def _register(clock, data, out):
    return _cell("$dff", {"CLK": [clock], "D": [data], "Q": [out]}, inputs=("CLK", "D"))


def test_a_clock_that_is_data_too_is_drawn_to_what_reads_it():
    gate = _cell("$and", {"A": [2], "B": [3], "Y": [5]}, inputs="AB")
    top = _module(
        [("clk", "input", [2]), ("on", "input", [3]), ("clk_out", "output", [2]), ("y", "output", [5]), ("z", "output", [6])],
        [("$1", gate), ("$2", _register(2, 7, 6))], [("clk", [2])], top="1",
    )
    module = _design(top=top).modules["top"]
    assert _wires(module) == [("clk", "clk_out", ("clk",)), ("clk", "logic", ("clk",)), ("on", "logic", ("on",)), ("logic", "y", ("y",)), ("logic 2", "z", ("z",))]
    assert module.everywhere_text() == "clk (but where it is data)"


def test_a_clock_is_drawn_to_the_module_that_reads_it_as_data_and_to_no_other():
    counts = _module([("c", "input", [2]), ("q", "output", [3])], [("$1", _register(2, 4, 3))])
    looks = _module([("c", "input", [2]), ("q", "output", [3])], [("$1", _cell("$not", {"A": [2], "Y": [3]}, inputs="A"))])
    top = _module(
        [("beat", "input", [2]), ("a", "output", [3]), ("b", "output", [4])],
        [("one", _cell("counts", {"c": [2], "q": [3]}, inputs="c")), ("two", _cell("looks", {"c": [2], "q": [4]}, inputs="c"))], top="1",
    )
    assert _wires(_design(top=top, counts=counts, looks=looks).modules["top"]) == [("beat", "two", ("beat",)), ("one", "a", ("a",)), ("two", "b", ("b",))]


def test_a_reset_read_by_gates_is_still_not_drawn(design):
    assert not [names for _source, _target, names in _wires(design.modules["top"]) if "reset" in names]


def test_a_port_left_open_keeps_its_width():
    top = _module([], [("one", _cell("counter_Brtl", {"count": []}))], top="1")
    assert list(map(str, _design(top=top, counter_Brtl=COUNTER).modules["top"].boxes[0].ports)) == ["count [2]"]


def test_a_wire_in_both_directions_reaches_its_pin():
    one = _cell("leaf", {"sda": [2]})
    one["port_directions"] = {"sda": "inout"}
    top = _module([("sda", "inout", [2])], [("one", one)], [("sda", [2])], top="1")
    assert _wires(_design(top=top, leaf=_module([("sda", "inout", [2])])).modules["top"]) == [("one", "sda", ("sda",))]


@pytest.mark.parametrize("text", [b"", b"[]", b'{"modules": {}}', b'{"modules": {"a": 3}}', b'{"modules": {"a": {"ports": 1}}}'])
def test_what_is_no_netlist_is_refused(text):
    with pytest.raises(BlocksError):
        read_design(text)


@pytest.mark.parametrize("src", ["/etc/passwd:3.1", "../a.v:3.1", "a.v", "a.v:x", "build/blocks/top.v:4.1"])
def test_a_place_out_of_the_sources_leads_nowhere(src):
    top = _module([], [("one", _cell("leaf", {}, src))], top="1")
    assert _design(top=top, leaf=_module([])).modules["top"].boxes[0].path == ""


def test_as_text(design):
    assert blocks_text(design, "") == """\
top
  in   clk, reset
  out  led [4]
everywhere, so not among the wires: clk, reset
boxes
  number: counter, a.vhd:15
    in   clk, enable
    out  count [8]
  slow: divider, a.vhd:14
    in   clk
    out  tick
  logic: a.vhd:16
wires
  number -> logic: count[7:4]
  slow -> number: tick
  logic -> led: led [4]
modules: counter, divider, top"""


def test_a_module_is_found_by_its_name_in_the_code(design):
    assert blocks_text(design, "counter").startswith("counter\n")
    assert blocks_text(design, "slow").startswith("divider\n")
    with pytest.raises(BlocksError, match="no module nor box named nope"):
        blocks_text(design, "nope")


@pytest.mark.parametrize("mark", [".", "__"])
def test_a_module_made_in_python_is_named_without_those_that_hold_it(mark):
    inner, deeper = f"Top{mark}uart", f"Top{mark}uart{mark}tx"
    top = _module([], [("uart", _cell(inner, {}, "src/top.py:12"))], top="1")
    modules = {"Top": top, inner: _module([], [("tx", _cell(deeper, {}, "/usr/lib/x.py:3"))]), deeper: _module([])}
    design = read_design(json.dumps({"modules": modules}).encode(), "python")
    assert [module.title for module in design.modules.values()] == ["Top", "uart", "tx"]
    (uart,), (tx,) = design.modules["Top"].boxes, design.modules[inner].boxes
    assert (uart.title, uart.path, uart.line, tx.path) == ("uart", "src/top.py", 11, "")


def test_the_signal_of_a_wires_name():
    assert [signal_name(said) for said in ("led [4]", "led[2:0]", "led[3]", "2 bits of led", "tick")] == ["led"] * 4 + ["tick"]
