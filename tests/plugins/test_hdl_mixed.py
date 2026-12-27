"""A design in VHDL and Verilog: the steps are made as they are run, here by hand."""

import json
import os

import pytest

from candide.plugins.hdl_blocks import read_design
from candide.plugins.hdl_design import reading
from candide.plugins.hdl_project import MIXED, Project, ProjectError

MID = """entity Mid is
  generic (Width, Deep : integer range 1 to (2 + 3) := 3; Fast : boolean := false; First : ieee.std_logic_1164.std_logic;
    Code : std_logic_vector(3 downto 0); Name : string; Step : time := 1 ns);
  port (Clk : in std_logic; Out_Q : out std_logic);
end entity;
"""
TOP = "module top(input clk, output q);\n  Mid m (.clk(clk), .OUT_q(q));\nendmodule\n"


@pytest.fixture
def project(tmp_path):
    for path, text in {"src/mid.vhd": MID, "src/top.v": TOP, "src/leaf cell.v": "module leaf(input a);\nendmodule\n"}.items():
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text)
    (tmp_path / "out").mkdir()
    return tmp_path


def _reading(root, top="top"):
    return reading(root, Project(top, ("src/*",)), "out", lambda path: path.read_text(), lambda name: name)


def _netlist(root, cells, **more):
    modules = {"top": {"attributes": {"top": "1"}, "ports": {}, "cells": cells, "netnames": {}}, **more}
    (root / "out/mixed.json").write_text(json.dumps({"modules": modules}))


def _cell(**parameters):
    return {"type": "Mid", "attributes": {}, "parameters": parameters, "connections": {"clk": [2], "OUT_q": [3]}}


def _made(root, name, module="Mid"):
    (root / f"out/{name}.v").write_text(f"module {module}\n  (input  Clk,\n   output [3:0] Out_Q);\n  assign Out_Q = 0;\nendmodule\n")


def test_what_verilog_uses_of_vhdl_is_made_with_its_generics(project):
    design = _reading(project)
    assert (design.language, design.top_option, design.script) == (MIXED, " -top top", 'read_json "out/mixed.json"; ')
    steps = iter(design.before)
    assert " ".join(next(steps)) == "yosys -q -f verilog -sv -p hierarchy -top top; proc; write_json out/mixed.json src/leaf cell.v src/top.v"
    five, minus = f"{5:032b}", "1" * 32
    _netlist(project, {"one": _cell(Width=five, Fast="1", FIRST="0", Code="1010", Name="01 "), "two": _cell(**{"$1": minus}), "same": _cell(width=minus)})
    ghdl = "ghdl synth --std=08 -fsynopsys -frelaxed --workdir=out --out=verilog -Wno-binding"
    assert " ".join(next(steps)) == f"{ghdl} -gCode=1010 -gFirst='0' -gFast=true -gName=01 -gWidth=5 -o=out/mid_B1.v src/mid.vhd -e mid"
    _made(project, "mid_B1")
    assert " ".join(next(steps)) == f"{ghdl} -gWidth=-1 -o=out/mid_B2.v src/mid.vhd -e mid"
    _made(project, "mid_B2", "mid")
    assert next(steps)[-1] == (
        'read_json "out/mixed.json"; read_verilog -sv -nooverwrite "out/mid_B1.v" "out/mid_B2.v" "src/leaf cell.v" "src/top.v"; '
        "hierarchy -top top; proc; write_json out/mixed.json"
    )
    netlist = json.loads((project / "out/mixed.json").read_text())["modules"]["top"]["cells"]
    assert [(cell["type"], cell["parameters"], list(cell["connections"])) for cell in netlist.values()] == [
        ("mid_B1", {}, ["Clk", "Out_Q"]), ("mid_B2", {}, ["Clk", "Out_Q"]), ("mid_B2", {}, ["Clk", "Out_Q"]),
    ]
    assert (project / "out/mid_B2.v").read_text().startswith("module mid_B2\n")
    _netlist(project, {}, mid_B1={"cells": {}}, mid_B2={"cells": {}})
    assert list(steps) == []


def test_a_top_in_vhdl_is_found_as_ghdl_spells_it(project):
    design = _reading(project, "MID")
    steps = iter(design.before)
    assert next(steps)[-4:] == ("-o=out/design.v", "src/mid.vhd", "-e", "mid")
    _made(project, "design")
    assert "hierarchy -top Mid;" in next(steps)[-4] and design.top_option == ""


@pytest.mark.parametrize(("parameters", "said"), [
    ({"Step": "1"}, "Mid: its generic Step is a time"), ({"None": "1"}, "Mid has no generic None"), ({"$9": "1"}, "Mid has no generic"),
    ({"Width": "1x"}, "cannot be '1x'"),
])
def test_what_cannot_be_given_is_said(project, parameters, said):
    steps = iter(_reading(project).before)
    next(steps)
    _netlist(project, {"one": _cell(**parameters)})
    with pytest.raises(ProjectError, match=said):
        next(steps)


@pytest.mark.skipif(os.name == "nt", reason="no such name there")
def test_a_files_name_is_no_command_of_yosys(project):
    (project / 'src/a"; exec -- touch x; ".v').write_text("")
    steps = iter(_reading(project).before)
    next(steps)
    _netlist(project, {"one": _cell()})
    next(steps)
    _made(project, "mid_B1")
    with pytest.raises(ProjectError, match="a file's name has letters"):
        next(steps)


def test_each_module_is_shown_as_its_language_names_it():
    made = {"src": "build/blocks/mid_B1.v:1.1", "hdlname": "mid_B1"}
    modules = {
        "top": {"attributes": {"top": "1", "src": "top.v:1.1"}, "ports": {}, "netnames": {}, "cells": {"m": {"type": "mid_B1", "attributes": {}, "connections": {}}}},
        "mid_B1": {"attributes": made, "ports": {}, "cells": {}, "netnames": {}},
        "my_Block": {"attributes": {"src": "b.v:1.1"}, "ports": {}, "cells": {}, "netnames": {}},
    }
    design = read_design(json.dumps({"modules": modules}).encode(), MIXED)
    assert [module.title for module in design.modules.values()] == ["top", "mid", "my_Block"]
    assert design.modules["top"].boxes[0].title == "mid"
