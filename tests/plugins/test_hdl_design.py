"""The design as Yosys reads it, with fake programs: what they are asked, when again, what is said when they fail."""

import json
import os

import pytest

from candide.core.trust import Trust
from candide.plugins.fpga import FpgaError
from candide.plugins.hdl_netlist import BlocksError
from candide.plugins.hdl_project import ProjectError
from conftest import write_program
from plugins.test_fpga import new_core
from candide.plugins import fpga, hdl_design
from candide.plugins.hdl_blocks import Design

NETLIST = {"modules": {"counter": {"attributes": {"top": "1"}, "ports": {}, "cells": {}, "netnames": {}}}}
TOOL = """
import os, pathlib, sys, time
# A file each: on Windows two programs that add to one at the same time lose a line.
with open(f"asked.{{time.time_ns():020}}.{{os.getpid()}}", "w") as asked:
    print({name!r}, *sys.argv[1:], file=asked)
said = pathlib.Path("said_{name}")
if said.exists():
    print(said.read_text())
    sys.exit(1)
if {name!r} == "yosys":
    pathlib.Path("build/blocks/design.json").write_text({netlist!r})
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    bin = tmp_path / "bin"
    bin.mkdir()
    for name in ("ghdl", "yosys"):
        write_program(bin, name, TOOL.format(name=name, netlist=json.dumps(NETLIST)))
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src/Counter.vhd").write_text("entity Counter is\nend entity;\n")
    (root / "fpga.toml").write_text('top = "Counter"\nsources = ["src/*"]\n')
    Trust().trust(root)
    return root


@pytest.fixture
def core(project):
    core = new_core(project)
    stop = fpga.activate(core)
    yield core
    stop()


def _asked(project):
    """Without what is checked as a file is saved."""
    lines = [line for file in sorted(project.glob("asked.*")) for line in file.read_text().splitlines()]
    return [line for line in lines if "candide-hdl-" not in line]


def _changed(core, *paths):
    for told in list(core.workspace._observers):
        told(set(paths))


def test_vhdl_goes_through_ghdl(project, core):
    assert core.hdl_design.design().top == "counter"
    ghdl, yosys = _asked(project)
    assert ghdl == "ghdl synth --std=08 -fsynopsys -frelaxed --workdir=build/blocks --out=verilog -o=build/blocks/design.v src/Counter.vhd -e counter"
    assert yosys == "yosys -q -f verilog -sv -p hierarchy -auto-top; proc; write_json build/blocks/design.json build/blocks/design.v"


def test_what_names_the_states_is_read_in_the_project_only(project, core, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(hdl_design, "read_design", lambda _netlist, _language, read, files: asked.extend([read, files]) or Design("counter", {}))
    (tmp_path / "secret.vh").write_text("localparam A = 1;")
    (project / "src/link.vh").symlink_to(tmp_path / "secret.vh")
    core.hdl_design.design()
    read, files = asked
    assert files == ["src/Counter.vhd"] and read("src/Counter.vhd").startswith("entity")
    assert read(str(tmp_path / "secret.vh")) is None and read("src/link.vh") is None and read("../secret.vh") is None


def test_verilog_goes_to_yosys_as_it_is(project, core):
    (project / "src/Counter.vhd").unlink()
    (project / "src/counter.v").write_text("module Counter(input clk);\nendmodule\n")
    core.hdl_design.design()
    (yosys,) = _asked(project)
    assert "-top Counter; proc" in yosys and yosys.endswith(" src/counter.v")


def test_it_is_read_again_only_when_a_file_changed(project, core):
    told = []
    stop = core.hdl_design.observe(lambda: told.append(1))
    core.hdl_design.design()
    core.hdl_design.design()
    assert len(_asked(project)) == 2
    _changed(core, "README.md", "build/blocks/design.v")
    core.hdl_design.design()
    assert (len(_asked(project)), told) == (2, [])
    _changed(core, "src/Counter.vhd")
    core.hdl_design.design()
    assert (len(_asked(project)), told) == (4, [1])
    stop()


@pytest.mark.parametrize("name", ["ghdl", "yosys"])
def test_what_the_tool_says_is_the_reason(project, core, name):
    (project / f"said_{name}").write_text("reading\nsrc/Counter.vhd:3:1:error: no declaration for x\nmore")
    with pytest.raises(BlocksError, match="^src/Counter.vhd:3:1:error: no declaration for x$"):
        core.hdl_design.design()


def test_an_old_netlist_is_not_shown_for_a_new_one(project, core):
    (project / "build/blocks").mkdir(parents=True)
    (project / "build/blocks/design.json").write_text(json.dumps(NETLIST))
    write_program(project.parent / "bin", "yosys", "")
    with pytest.raises(BlocksError, match="no netlist"):
        core.hdl_design.design()


def test_a_top_that_no_file_has(project, core):
    (project / "src/Counter.vhd").write_text("")
    with pytest.raises(ProjectError, match="no module named Counter in the sources"):
        core.hdl_design.design()


def test_without_trust_nothing_runs(tmp_path, project):
    other = tmp_path / "other"
    other.mkdir()
    (other / "fpga.toml").write_text('top = "a"\n')
    core = new_core(other)
    stop = fpga.activate(core)
    with pytest.raises(FpgaError, match="trust this folder"):
        core.commands.run("fpga.blocks")
    stop()


def test_agents_read_it_as_text(core):
    assert core.commands.run("fpga.blocks").startswith("counter\n")
    assert core.commands.run("fpga.blocks", module="counter").startswith("counter\n")
