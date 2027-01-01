"""Yosys and nextpnr run by a project's own build."""

from candide.plugins.chip_messages import build_diagnostics, chip_note

SAID = [
    "[1/2] python gateware.py",
    " Yosys 0.58 (git sha1 157aabb58)",
    "Warning: Replacing memory \\storage with list of registers. See top.v:2",
    "Warning: Replacing memory \\storage with list of registers. See top.v:2",
    "Info: Device utilisation:",
    "Info: \t                 IOB:      12/    384     3%",
    "Info: \t                LUT4:    5184/  20736    25%",
    "Info: Max frequency for clock 'sys_clk': 61.00 MHz (PASS at 48.00 MHz)",
    "Warning: Max frequency for clock 'sys_clk': 40.11 MHz (FAIL at 48.00 MHz)",
]


def test_the_chips_tools_are_read_in_any_build(tmp_path):
    gateware = tmp_path / "build" / "gateware"
    gateware.mkdir(parents=True)
    (gateware / "top.v").write_text("module top;\nreg storage;\nendmodule\n")
    (fact,) = build_diagnostics(SAID, gateware, tmp_path)
    assert (fact.location.path, fact.location.range.start.line, fact.data["severity"]) == ("build/gateware/top.v", 1, "warning")
    assert chip_note(SAID) == "25.0 % of the chip's logic used, clock sys_clk up to 40 MHz (48 needed, TOO SLOW)"


def test_a_build_without_them_is_read_as_before(tmp_path):
    lines = ["a.c:1:2: warning: unused", "Warning: a thing. See a.c:1"]
    assert [fact.message for fact in build_diagnostics(lines, tmp_path, tmp_path)] == ["unused"] and chip_note(lines) == ""
