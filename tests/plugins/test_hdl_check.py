"""Verilog and VHDL are checked as they are saved. The tools are fake: a wrong file has the word MISTAKE."""

import os
import threading
import time

import pytest

from candide.core.files import when_not_read
from candide.core.trust import Trust
from candide.plugins import fpga, hdl_check
from candide.plugins.hdl_check import SOURCE
from conftest import write_program
from plugins.test_fpga import new_core

READER = """
import pathlib, sys
files = [each for each in sys.argv[1:] if each.endswith((".v", ".vhd"))]
wrong = [each for each in files if "MISTAKE" in pathlib.Path(each).read_text()]
for each in wrong:
    print(f"{each}:2:3:%serror: expected ';'")
sys.exit(1 if wrong else 0)
"""
IVERILOG = """
import pathlib, sys
if any("MISTAKE" in pathlib.Path(each).read_text() for each in sys.argv[1:] if each.endswith(".v")):
    print("blinky.v:3: syntax error")
    print("I give up.")
    sys.exit(2)
"""
LINTER = 'print("%Warning-LATCH: blinky.v:1:8: Latch inferred")\nprint("%Warning-UNUSEDSIGNAL: blinky.v:1:8: Signal is not used")'
DESIGN = "module blinky (input clk);\nendmodule\n"
BENCH = "module blinky_tb;\n  blinky dut (.clk(clk));\nendmodule\n"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The two files of a beginner, and nothing else."""
    bin, root = tmp_path / "bin", tmp_path / "blinky"
    bin.mkdir()
    root.mkdir()
    for name, text in (("slang", READER % " "), ("ghdl", READER % ""), ("verilator", LINTER), ("iverilog", IVERILOG), ("vvp", "")):
        write_program(bin, name, text)
    monkeypatch.setenv("PATH", str(bin), prepend=os.pathsep)
    (root / "blinky.v").write_text(DESIGN)
    (root / "blinky_tb.v").write_text(BENCH)
    return root


@pytest.fixture
def core(folder):
    Trust().trust(folder)
    core = new_core(folder)
    stop = fpga.activate(core)
    _until(lambda: LATCH in _facts(core))  # the check made as the project opens is over: it reads the files, which tests remove
    yield core
    stop()


def _facts(core):
    return [(fact.source, fact.location.path, fact.data["severity"], fact.message.partition(":")[0]) for fact in core.facts.all("diagnostic")]


def _save(core, name, text):
    (core.workspace.root / name).write_text(text)
    core.workspace._tell([(str(core.workspace.root / name), "modified")])


def _until(condition):
    end = time.monotonic() + 30  # a ceiling: ghdl and yosys run on a worker, slow on a busy computer
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.01)


WRONG = (SOURCE, "blinky.v", "error", "expected ';'")
LATCH = (SOURCE, "blinky.v", "warning", "Latch inferred")


def test_a_mistake_shows_when_the_file_is_saved_and_goes_when_it_is_repaired(core):
    _save(core, "blinky.v", DESIGN + "MISTAKE")
    _until(lambda: _facts(core) == [WRONG])
    _save(core, "blinky.v", DESIGN)
    _until(lambda: _facts(core) == [LATCH])


def test_a_build_says_it_in_the_same_words_and_once(core):
    _save(core, "blinky.v", DESIGN + "MISTAKE")
    _until(lambda: _facts(core))
    result = core.commands.run("fpga.simulate")
    assert result.exit_code != 0 and result.errors == 1
    _until(lambda: [each[1:] for each in _facts(core)] == [WRONG[1:]])  # the build's own, or the check's that ended after it
    _save(core, "blinky.v", DESIGN)
    _until(lambda: _facts(core) == [LATCH])


def test_a_build_and_a_check_that_end_together_do_not_remove_what_each_other_said(core, monkeypatch):
    checked, built = threading.Event(), threading.Event()
    forget, keep = hdl_check.HdlCheck._forget_the_builds, fpga.FpgaPlugin._replace_facts

    def forget_later(check, paths):
        checked.set()
        built.wait(1)
        forget(check, paths)

    def keep_then_say(plugin, source, facts):
        keep(plugin, source, facts)
        built.set()

    monkeypatch.setattr(hdl_check.HdlCheck, "_forget_the_builds", forget_later)
    monkeypatch.setattr(fpga.FpgaPlugin, "_replace_facts", keep_then_say)
    _save(core, "blinky.v", DESIGN + "MISTAKE")
    assert checked.wait(10)
    core.commands.run("fpga.simulate")
    _until(lambda: len(_facts(core)) == 1)


def test_an_untrusted_folder_starts_nothing(folder):
    core = new_core(folder)
    stop = fpga.activate(core)
    try:
        _save(core, "blinky.v", DESIGN + "MISTAKE")
        time.sleep(0.3)
        assert _facts(core) == []
    finally:
        stop()


def _remove(core, *names):
    for name in names:
        when_not_read((core.workspace.root / name).unlink)
    core.workspace._tell([(str(core.workspace.root / name), "removed") for name in names])


def test_what_was_wrong_in_a_file_goes_with_it(core):
    _save(core, "other.v", "module other (input clk);\nendmodule\nMISTAKE\n")
    _until(lambda: (SOURCE, "other.v", "error", "expected ';'") in _facts(core))
    _remove(core, "other.v")
    _until(lambda: _facts(core) == [LATCH])
    _remove(core, "blinky.v", "blinky_tb.v")
    _until(lambda: _facts(core) == [])


def test_vhdl_is_read_by_ghdl(core):
    _remove(core, "blinky.v", "blinky_tb.v")
    _save(core, "counter.vhd", "entity counter is\n  port (clk : in bit);\nend entity;\n-- MISTAKE\n")
    _until(lambda: _facts(core) == [(SOURCE, "counter.vhd", "error", "expected ';'")])


def test_a_mistake_that_was_there_shows_as_the_project_opens_and_nothing_is_written(folder):
    (folder / "blinky.v").unlink()
    (folder / "blinky_tb.v").unlink()
    (folder / "counter.vhd").write_text("entity counter is\n  port (clk : in bit);\nend entity;\n-- MISTAKE\n")
    Trust().trust(folder)
    core = new_core(folder)
    stop = fpga.activate(core)
    try:
        _until(lambda: _facts(core) == [(SOURCE, "counter.vhd", "error", "expected ';'")])
        assert not (folder / "build").exists()
    finally:
        stop()


def test_a_test_bench_is_written_for_the_shown_module(core):
    root = core.workspace.root
    with pytest.raises(fpga.FpgaError, match="blinky_tb.v is there already"):
        core.commands.run("fpga.new_bench")
    (root / "blinky_tb.v").unlink()
    (root / "rtl").mkdir()
    (root / "rtl/uart.sv").write_text("module uart(input clk, output tx);\nendmodule\n")
    assert core.commands.run("fpga.new_bench", path="rtl/uart.sv") == "rtl/uart_tb.sv"
    assert core.commands.run("fpga.new_bench", path="blinky.v") == "blinky_tb.v"
    core.workspace._tell([(str(root / name), "added") for name in ("rtl/uart.sv", "rtl/uart_tb.sv", "rtl/blinky_tb.v")])
    _until(lambda: [test.name for test in core.commands.run("fpga.model").tests] == ["blinky_tb", "uart_tb"])
    with pytest.raises(fpga.FpgaError, match="no module other"):
        core.commands.run("fpga.new_bench", module="other")


def test_a_file_out_of_the_project_is_not_read(core, tmp_path):
    (tmp_path / "secret.v").write_text("module secret(input clk);\nendmodule\n")
    when_not_read((core.workspace.root / "blinky_tb.v").unlink)
    assert core.commands.run("fpga.new_bench", path="../secret.v") == "blinky_tb.v"


def test_a_test_bench_goes_where_the_project_says(folder):
    (folder / "blinky_tb.v").unlink()
    (folder / "fpga.toml").write_text('top = "blinky"\nsources = ["*.v"]\ntests = ["test/*_tb.v"]\n')
    core = new_core(folder)
    stop = fpga.activate(core)
    assert core.commands.run("fpga.new_bench") == "test/blinky_tb.v"
    stop()
