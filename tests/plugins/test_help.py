import pathlib
import tomllib

import pytest

from candide.plugins import help


def test_the_manual_says_how_a_board_is_loaded():
    said = help.search("FPGA board template")
    assert "[fpga]" in said or "[new-project]" in said
    assert "![" not in help.page("fpga") and help.page("fpga.md") == help.page("fpga")


def test_what_is_not_there_is_said_with_the_pages():
    assert "microcontrollers" in help.search("zzzzqq")
    with pytest.raises(ValueError, match="microcontrollers"):
        help.page("../README")


def test_the_manual_is_in_the_package():
    told = tomllib.loads((pathlib.Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    assert told["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]["docs/manual"] == "candide/manual"
