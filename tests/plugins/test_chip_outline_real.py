"""The whole chip's outline against the real nextpnr: a fake cannot say what a chip holds."""

import threading

import pytest

from candide.core import fpga_tools
from candide.core.runner import LocalRunner
from candide.core.trust import Trust
from candide.plugins.chip_outline import ChipOutlines
from candide.plugins.fpga_boards import read_board


@pytest.fixture(autouse=True)
def _nextpnr(tmp_path):
    """The tools of oss-cad-suite, or those of this machine."""
    if fpga_tools.program("nextpnr-ice40", tmp_path) is None:
        pytest.skip("no nextpnr")


@pytest.mark.timeout(120)
def test_the_outline_of_an_ice40_says_where_its_memories_and_multipliers_are(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    Trust().trust(root)
    board = read_board("icebreaker")
    outlines, came = ChipOutlines(root, lambda: board, lambda: "", LocalRunner(), lambda name: fpga_tools.program(name, root)), threading.Event()
    assert outlines.outline(came.set) is None and came.wait(60)
    found = outlines.outline(came.set)
    assert found is not None
    assert found.height == 32  # the iCE40UP5K
    assert len(found.tiles["logic"]) == 660
    assert len(found.tiles["arithmetic"]) == 8
    assert len(found.tiles["memory"]) == 32  # its 30 blocks of memory, and the two tiles of the large ones
    assert len(found.tiles["pins"]) >= 47
