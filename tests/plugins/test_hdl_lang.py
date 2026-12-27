"""What the language servers of Verilog and VHDL are started with, and what is shown of what they say. The real ones, when they are
on the PATH, are asked too."""

import pathlib
import shutil
import time
import tomllib

import pytest

from candide.core import server_choice
from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins import hdl_lang
from candide.plugins.hdl_check import SOURCE as CHECK
from conftest import write_program
from plugins.test_fpga import new_core

COUNTER = "library ieee;\nuse ieee.std_logic_1164.all;\nentity counter is port (clk : in std_logic); end entity;\narchitecture a of counter is begin end;\n"
TOP = "library ieee;\nuse ieee.std_logic_1164.all;\nentity top is port (clk : in std_logic); end entity;\narchitecture a of top is begin\n  one : entity work.counter port map (clk);\nend;\n"


def _fact(path, line, message, source):
    return Fact("diagnostic", Location(path, Range(Position(line, 0), Position(line, 1))), source, 1, message, data={"severity": "error", "code": ""})


def test_the_files_of_a_project_are_one_library(tmp_path):
    said = tomllib.loads(hdl_lang.configuration(tmp_path, {"src/a.vhd": COUNTER, 'b "q".vhd': TOP}, {}))
    assert said["libraries"] == {"project": {"files": [str(tmp_path / "src/a.vhd"), str(tmp_path / 'b "q".vhd')]}}


def test_lessons_that_use_the_same_names_are_apart(tmp_path):
    said = tomllib.loads(hdl_lang.configuration(tmp_path, {"1 one/top.vhd": TOP, "2-two/top.vhd": TOP, "2-two/counter.vhd": COUNTER, "top.vhd": "-- entity top is\n"}, {}))
    assert [[pathlib.Path(each).relative_to(tmp_path).as_posix() for each in library["files"]] for library in said["libraries"].values()] == [
        ["1 one/top.vhd"], ["2-two/top.vhd", "2-two/counter.vhd"], ["top.vhd"],
    ]


def test_the_projects_own_libraries_keep_their_names(tmp_path):
    texts = {"maths/a.vhd": COUNTER, "maths/b/a.vhd": COUNTER, "top.vhd": TOP}
    said = tomllib.loads(hdl_lang.configuration(tmp_path, texts, {"maths/a.vhd": "maths", "maths/b/a.vhd": "maths"}))["libraries"]
    assert {name: len(library["files"]) for name, library in said.items()} == {"maths": 2, "project": 1}


def test_the_libraries_of_a_project_are_told_to_the_server(tmp_path):
    (tmp_path / "shared").mkdir()
    (tmp_path / "shared" / "counter.vhd").write_text(COUNTER)
    (tmp_path / "top.vhd").write_text(TOP)
    core = new_core(tmp_path)
    told = lambda: tomllib.loads(pathlib.Path(hdl_lang._environment(core)["VHDL_LS_CONFIG"]).read_text())["libraries"]
    assert set(told()) == {"project"}
    (tmp_path / "top.vhd").write_text("library shared;\n" + TOP)
    assert set(told()) == {"shared", "project"}
    (tmp_path / "fpga.toml").write_text('[libraries]\nbasics = ["shared/*.vhd"]\n')
    assert set(told()) == {"basics", "project"}


def test_a_project_with_its_own_list_keeps_it(tmp_path):
    root = tmp_path / "chip"
    root.mkdir()
    (root / "top.vhd").write_text(TOP)
    core = new_core(root)
    named = hdl_lang._environment(core)
    assert "top.vhd" in pathlib.Path(named["VHDL_LS_CONFIG"]).read_text()
    assert root not in pathlib.Path(named["VHDL_LS_CONFIG"]).parents
    (root / "vhdl_ls.toml").write_text("[libraries]\n")
    assert hdl_lang._environment(core) == {}


def test_a_line_the_check_speaks_of_is_not_said_twice(tmp_path):
    (tmp_path / "top.v").write_text("module top;\nendmodule\n")
    core = new_core(tmp_path)
    stop = hdl_lang.activate(core)
    server = core.code_model.provider_of("verilog")
    shown = lambda: [fact.message for fact in core.facts.of("top.v", "diagnostic") if fact.source == "lsp:verilog"]

    class Item:
        def __init__(self, line, message):
            self.range, self.message, self.severity, self.code = Range(Position(line, 0), Position(line, 1)), message, "error", ""

    core.facts.replace(CHECK, "top.v", [_fact("top.v", 1, "a ';' is missing", CHECK)])
    server._publish_diagnostics("top.v", 1, [Item(0, "other"), Item(1, "expected ';'"), Item(3, "related: Previously defined here")])
    assert shown() == ["other"]
    core.facts.replace(CHECK, "top.v", [])
    server.say_again(["top.v", "gone.v"])
    assert shown() == ["other", "expected ';'"]
    stop()


def test_a_formatter_that_reads_a_file_is_given_the_text_as_it_is_in_the_editor(tmp_path, monkeypatch):
    bin, root = tmp_path / "bin", tmp_path / "chip"
    bin.mkdir()
    root.mkdir()
    write_program(bin, "ghdl", """
import pathlib, sys
text = pathlib.Path(sys.argv[-1]).read_text()
if "MISTAKE" in text:
    sys.exit(f"{sys.argv[-1]}:1:1: unexpected token")
sys.stdout.write(text.upper())
""")
    monkeypatch.setenv("PATH", str(bin))
    (root / "top.vhd").write_text("on the disk\n")
    core = new_core(root)
    stop = hdl_lang.activate(core)
    core.settings.set_entry("formatters", "vhdl", "ghdl")
    core.documents.open("top.vhd")
    core.documents.change("top.vhd", "typed\n")
    ask = core.code_model.provider_of("vhdl").formatting_async
    assert [edit.new_text for edit in ask("top.vhd", 2, True).result(10)] == ["TYPED\n"]
    core.documents.change("top.vhd", "MISTAKE\n")
    with pytest.raises(RuntimeError, match="^top.vhd:1:1: unexpected token$"):
        ask("top.vhd", 2, True).result(10)
    stop()


def _wait(answer, seconds=20):
    until = time.monotonic() + seconds
    while not (got := answer()) and time.monotonic() < until:
        time.sleep(0.1)
    return got


@pytest.mark.parametrize("language, end, design, top, line, byte", [
    ("vhdl", "vhd", COUNTER, TOP, 4, 22),
    ("verilog", "v", "module counter (input clk);\nendmodule\n", "module top (input clk);\n  counter one (.clk(clk));\nendmodule\n", 1, 4),
])
def test_the_real_server_goes_from_one_file_to_the_other(tmp_path, language, end, design, top, line, byte):
    root = tmp_path / "chip"
    root.mkdir()
    (root / f"counter.{end}").write_text(design)
    (root / f"top.{end}").write_text(top)
    Trust().trust(root)
    core = new_core(root)
    server = server_choice.chosen(core.languages.get(language))
    if not shutil.which(server.command[0]):
        pytest.skip(f"{server.name} is not on the PATH")
    core.settled.set()
    stop = hdl_lang.activate(core)
    core.documents.open(f"top.{end}")
    place = Location(f"top.{end}", Range(Position(line, byte), Position(line, byte)))
    found = _wait(lambda: core.code_model.provider_of(language).definition(place))
    assert [each.path for each in found] == [f"counter.{end}"]
    stop()
