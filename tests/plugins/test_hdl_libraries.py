"""Which library of VHDL each file is in, and the commands of GHDL that say so."""

import shutil
import time

import pytest

from candide.core.facts import Fact
from candide.core.location import Location, Position, Range
from candide.core.trust import Trust
from candide.plugins import fpga
from candide.plugins.hdl_libraries import Libraries, found_in, libraries_of, without_consequences
from candide.plugins.hdl_project import Project, ProjectError, read_project
from plugins.test_fpga import new_core

_PACKAGE = "library ieee; use ieee.std_logic_1164.all;\npackage p is\nend package;\npackage body p is\nend package body;\n"
_USER = "library ieee;\nuse ieee.std_logic_1164.all;\nLIBRARY Maths, other;\nuse maths.p.all; -- library ghosts;\nentity top is\nend entity;\n"


def test_a_folder_with_the_name_of_a_library_holds_its_files():
    texts = {"lib/Maths/deep/p.vhd": _PACKAGE, "lib/maths/q.vhd": "entity q is\nend entity;\n", "src/top.vhd": _USER, "ghosts/a.vhd": ""}
    assert found_in(texts) == {"lib/Maths/deep/p.vhd": "maths", "lib/maths/q.vhd": "maths"}


def test_the_nearest_of_two_such_folders_counts():
    assert found_in({"other/maths/p.vhd": _PACKAGE, "maths/other/x.vhd": "", "top.vhd": _USER}) == {"other/maths/p.vhd": "maths", "maths/other/x.vhd": "other"}


def test_what_the_code_names_with_the_library_is_in_it_and_what_that_calls_work():
    texts = {
        "rtl/p.vhd": _PACKAGE,
        "rtl/cpu.vhd": "library core;\nuse core.p.all;\nentity cpu is\nend entity;\narchitecture r of cpu is\nbegin\n  u : entity work.alu;\nend;\n",
        "rtl/alu.vhd": "use work.bits.all;\nentity alu is\nend entity;\n",
        "rtl/bits.vhd": "package bits is\nend package;\n",
        "rtl/top.vhd": "library core;\nentity top is\nend entity;\narchitecture r of top is\nbegin\n  u : entity core.cpu;\n  v : entity work.own;\nend;\n",
        "rtl/own.vhd": "entity own is\nend entity;\n",
    }
    assert found_in(texts) == dict.fromkeys(["rtl/p.vhd", "rtl/cpu.vhd", "rtl/alu.vhd", "rtl/bits.vhd"], "core")


def test_a_project_that_names_no_library_of_its_own_has_one():
    assert found_in({"ieee/a.vhd": _PACKAGE, "work/b.vhd": "library work;\nuse work.p.all;\nentity b is\nend entity;\n"}) == {}


def test_a_unit_declared_twice_is_nobodys():
    assert found_in({"a/p.vhd": _PACKAGE, "b/p.vhd": _PACKAGE, "top.vhd": _USER}) == {}


def test_what_ghdl_is_told():
    files, how = ["top.vhd", "maths/p.vhd", "maths/q.vhd"], ("--std=08",)
    alone, both = Libraries(), Libraries({"maths/p.vhd": "maths", "maths/q.vhd": "maths"}, {"p": "maths", "q": "maths"})
    assert alone.imports("ghdl", how, files) == (("ghdl", "-i", "--std=08", *files),)
    assert alone.arguments(files, "top") == tuple(files) and alone.where("w", "top") == ()
    ours, theirs = ("top.vhd",), ("maths/p.vhd", "maths/q.vhd")
    assert both.imports("ghdl", how, files) == (("ghdl", "-i", "--std=08", *ours), ("ghdl", "-i", "--std=08", "--work=maths", *theirs))
    assert both.arguments(files, "Top") == ("--work=maths", *theirs, "--work=work", *ours) and both.where("w", "top") == ("-Pw",)
    assert both.arguments(files, "Q") == ("--work=work", *ours, "--work=maths", *theirs) and both.where("w", "Q") == ("-Pw", "--work=maths")


def test_a_project_says_its_libraries(tmp_path):
    for name in ("a.vhd", "b.vhd", "top.vhd"):
        (tmp_path / name).write_text(_USER)
    (tmp_path / "fpga.toml").write_text('top = "top"\nsources = ["top.vhd"]\n[libraries]\nMaths = ["a.vhd"]\n')
    project = read_project(tmp_path)
    assert project.sources == ("a.vhd", "top.vhd")
    assert libraries_of(tmp_path, project, ["a.vhd", "top.vhd"], lambda file: file.read_text()) == Libraries({"a.vhd": "maths"}, {"top": "maths"})


@pytest.mark.parametrize("said", ['"-x" = ["a.vhd"]', 'maths = "a.vhd"', 'maths = ["../a.vhd"]', 'ieee = ["a.vhd"]', "maths = [1]"])
def test_a_library_that_is_none_is_said(tmp_path, said):
    (tmp_path / "fpga.toml").write_text(f"[libraries]\n{said}\n")
    with pytest.raises(ProjectError, match="libraries"):
        read_project(tmp_path)


def test_a_project_without_the_file_has_none():
    assert Project("top", ("a.vhd",)).libraries == {}


def _fact(path, line, message):
    at = Position(line, 0)
    return Fact("diagnostic", Location(path, Range(at, at)), "hdl", None, message, data={"severity": "error"})


def test_a_library_that_is_elsewhere_is_said_once_without_what_follows():
    kept = [_fact("a.vhd", 9, "expected ';'"), _fact("a.vhd", 3, 'unit "q" not found in library "maths"'), _fact("b.vhd", 1, 'no declaration for "x"')]
    lost = [
        _fact("a.vhd", 1, 'cannot find resource library "unisim"'), _fact("a.vhd", 2, "No such library 'UNISIM'"),
        _fact("c.vhd", 2, 'unit "vcomponents" not found in library "unisim"'), _fact("c.vhd", 5, 'no declaration for "ibuf"'),
        _fact("a.vhd", 2, 'unit "vcomponents" not found in library "unisim"'), _fact("a.vhd", 7, 'no declaration for "bufg"'), _fact("a.vhd", 8, "No declaration of 'bufg'"),
    ]
    note, other, *rest = without_consequences([*lost, *kept])
    assert rest == kept and (note.location.range.start.line, note.data["severity"]) == (1, "note")
    assert note.message == other.message and note.message.startswith("The library unisim is not in this project") and other.location.path == "c.vhd"


# The real tools

_CLOCKED = "library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;\n"
_FILES = {
    "lib/maths/kinds.vhd": f"{_CLOCKED}package kinds is\n  subtype count_t is unsigned(3 downto 0);\n"
    "  component counter is port (clk : in std_logic; n : out count_t); end component;\n  component missing is port (clk : in std_logic); end component;\nend package;\n",
    "lib/maths/counter.vhd": f"{_CLOCKED}use work.kinds.all;\nentity counter is port (clk : in std_logic; n : out count_t); end entity;\n"
    "architecture r of counter is\n  signal now_n : count_t := (others => '0');\nbegin\n  now_n <= now_n + 1 when rising_edge(clk);\n  n <= now_n;\n"
    "  -- psl default clock is rising_edge(clk);\n  -- psl follows : assert always now_n < 16;\nend architecture;\n",
    "lib/maths/tb/counter_tb.vhd": f"{_CLOCKED}use work.kinds.all;\nentity counter_tb is end entity;\narchitecture sim of counter_tb is\n"
    "  signal clk : std_logic := '0';\n  signal n : count_t;\nbegin\n  clk <= not clk after 5 ns;\n  dut : counter port map (clk => clk, n => n);\n"
    "  process begin wait for 32 ns; assert n = 3 report \"n is wrong\" severity failure; wait; end process;\nend architecture;\n",
    "rtl/top.vhd": f"library maths;\n{_CLOCKED}use maths.kinds.all;\nentity top is port (clk : in std_logic; led : out std_logic); end entity;\n"
    "architecture r of top is\n  signal n : count_t;\nbegin\n  u : counter port map (clk => clk, n => n);\n  led <= n(3);\nend architecture;\n",
    "rtl/top_tb.vhd": f"{_CLOCKED}entity top_tb is end entity;\narchitecture sim of top_tb is\n  signal clk, led : std_logic := '0';\nbegin\n  clk <= not clk after 5 ns;\n"
    "  dut : entity work.top port map (clk => clk, led => led);\n  process begin wait for 102 ns; assert led = '1' report \"no light\" severity failure; wait; end process;\nend architecture;\n",
}
_IN_PYTHON = """import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

@cocotb.test()
async def counts(dut):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    await ClockCycles(dut.clk, 5)
"""


@pytest.fixture
def core(tmp_path):
    if not all(map(shutil.which, ("tabbypy3", "sby", "yosys", "ghdl"))):
        pytest.skip("the FPGA tools are not on the PATH")
    root = tmp_path / "a chip"
    for path, text in _FILES.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    (root / "test_top.py").write_text(_IN_PYTHON)
    (root / "test_counter.py").write_text(_IN_PYTHON)
    Trust().trust(root)
    core = new_core(root)
    stop = fpga.activate(core)
    yield core
    stop()


def _said(core):
    return [(fact.location.path, fact.location.range.start.line + 1, fact.message) for fact in core.facts.all("diagnostic")]


def test_a_library_and_what_uses_it_are_simulated_and_proved(core):
    assert sorted(core.commands.run("fpga.tests")) == ["counter_tb", "prove counter", "test_counter::counts", "test_top::counts", "top_tb"]
    for bench in ("counter_tb", "top_tb", "test_counter", "test_top"):
        result = core.commands.run("fpga.simulate", bench=bench)
        assert (bench, result.exit_code, result.errors, _said(core)) == (bench, 0, 0, [])
    assert core.commands.run("fpga.prove").exit_code == 0 and _said(core) == []


def test_the_design_that_uses_a_library_has_its_diagram(core):
    assert "counter" in core.commands.run("fpga.blocks")


def test_a_mistake_in_a_library_is_said_once_and_there(core):
    file = core.workspace.root / "lib/maths/counter.vhd"
    file.write_text(file.read_text().replace("now_n + 1", "now_n + oops"))
    core.workspace._tell([(str(file), "modified")])
    end = time.monotonic() + 30
    while not _said(core) and time.monotonic() < end:
        time.sleep(0.05)
    assert _said(core) == [("lib/maths/counter.vhd", 9, 'no declaration for "oops"')]


def test_a_file_that_ghdl_cannot_read_hides_nothing_of_the_others(core):
    root = core.workspace.root
    (root / "lib/maths/apart.vhd").write_text("entity apart is\nend entity\n")
    (root / "lib/maths/empty.vhd").write_text("-- nothing yet\n")
    (root / "rtl/top.vhd").write_text(_FILES["rtl/top.vhd"].replace("n(3)", "oops"))
    core.workspace._tell([(str(root / path), "modified") for path in ("lib/maths/apart.vhd", "lib/maths/empty.vhd", "rtl/top.vhd")])
    end = time.monotonic() + 30
    while len(_said(core)) < 1 and time.monotonic() < end:
        time.sleep(0.05)
    assert ("rtl/top.vhd", 11, 'no declaration for "oops"') in _said(core)


_OLD = """library ieee;
use ieee.std_logic_1164.all;
use ieee.std_logic_unsigned.all;
entity old is port (clk : in std_logic; q : out std_logic_vector(1 downto 0)); end entity;
architecture r of old is
  shared variable kept : std_logic_vector(1 downto 0) := "00";
begin
  process (clk) begin if rising_edge(clk) then kept := kept + 1; end if; end process;
  process (clk) begin if rising_edge(clk) then q <= kept; end if; end process;
end architecture;
"""


def test_the_vhdl_of_older_tools_is_taken(core):
    root = core.workspace.root
    (root / "rtl/top.vhd").unlink()
    (root / "fpga.toml").write_text('top = "old"\n')
    (root / "rtl/old.vhd").write_text(_OLD)
    (root / "rtl/top_tb.vhd").write_text(_FILES["rtl/top_tb.vhd"].replace("work.top port map (clk => clk, led => led)", "work.old port map (clk => clk, q => open)").replace("assert led = '1' report \"no light\" severity failure; ", ""))
    core.workspace._tell([(str(root / path), kind) for path, kind in (("rtl/top.vhd", "deleted"), ("rtl/old.vhd", "added"), ("rtl/top_tb.vhd", "modified"))])
    result = core.commands.run("fpga.simulate", bench="top_tb")
    assert (result.exit_code, result.errors) == (0, 0), _said(core)
    assert "old" in core.commands.run("fpga.blocks")
