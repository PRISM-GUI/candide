import os

import pytest

from candide.core import fpga_tools, vcd
from candide.core.vcd import WavesError
from candide.core.wave_files import read_waves
from candide.core.waves_view import Row, View, signals_named, with_rows
from conftest import write_program
from plugins.test_fpga import WAVES


@pytest.fixture
def folder(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(fpga_tools, "suite_dir", lambda: tmp_path / "suite")
    (tmp_path / "project").mkdir()
    return tmp_path


def _fst(folder):
    file = folder / "project/a.fst"
    file.write_bytes(b"not read here")
    return file


def test_a_vcd_file_is_read_as_it_is(folder):
    (folder / "project/A.VCD").write_text(WAVES)
    assert len(read_waves(folder / "project/A.VCD", folder / "project").signals) == 4


def test_an_fst_file_is_read_through_its_converter(folder, monkeypatch):
    monkeypatch.setenv("PATH", os.pathsep.join([str(folder / "bin"), "/usr/bin"]))
    write_program(folder / "bin", "fst2vcd", f"import sys; assert sys.argv[1].endswith('a.fst'); print({WAVES!r})")
    assert len(read_waves(_fst(folder), folder / "project").signals) == 4


def test_what_the_converter_makes_without_end_is_stopped(folder, monkeypatch):
    write_program(folder / "bin", "fst2vcd", f"print({WAVES!r})\nwhile True: print('0!')")
    monkeypatch.setattr(vcd.waves_in, "__defaults__", (3_000_000, 5_000))
    assert "Only the first" in read_waves(_fst(folder), folder / "project").note


def test_without_a_converter_it_says_where_there_is_one(folder):
    with pytest.raises(WavesError, match="GTKWave has it"):
        read_waves(_fst(folder), folder / "project")


def test_an_fst_file_that_is_none_says_so(folder):
    write_program(folder / "bin", "fst2vcd", "print('Could not open it, exiting.')\nraise SystemExit(255)")
    with pytest.raises(WavesError, match="fst2vcd found no waves"):
        read_waves(_fst(folder), folder / "project")


def test_only_a_file_is_read(folder):
    os.mkfifo(folder / "project/a.vcd") if hasattr(os, "mkfifo") else (folder / "project/a.vcd").mkdir()
    with pytest.raises(WavesError, match="no such file"):
        read_waves(folder / "project/a.vcd", folder / "project")


def test_the_signals_of_a_name_are_each_wire_once_the_outermost_first(folder):
    (folder / "a.vcd").write_text(WAVES)
    waves = read_waves(folder / "a.vcd", folder / "project")
    assert [signal.path for signal in signals_named(waves, "CLK")] == ["counter_tb.clk"]
    assert signals_named(waves, "none") == []
    assert [signal.path for signal in signals_named(waves, "clk", ("DUT",))] == ["counter_tb.dut.clk"]
    assert [signal.path for signal in signals_named(waves, "state", ("elsewhere",))] == ["counter_tb.dut.state"]
    clk, count, _, state = waves.signals
    view = with_rows(View((Row(clk),)), [state])
    assert ([row.signal.name for row in view.rows], view.selected) == (["clk", "state"], 1)
    assert with_rows(view, [clk]) == View(view.rows, selected=0)
