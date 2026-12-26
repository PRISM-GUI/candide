"""What agents ask about data files."""

import json

import pytest

from candide.core import science_file
from candide.core.science_file import Contents, Variable
from candide.plugins import data_tools
from plugins.test_fpga import new_core


@pytest.fixture
def core(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.csv").write_text("station,speed\nParis,1.5\nLyon,2.5\nParis,3.5\n")
    (root / "b.cdf").write_bytes(b"")
    (tmp_path / "out.csv").write_text("a\n1\n")
    core = new_core(root)
    data_tools.activate(core)
    yield core
    core.close()


def test_a_table_is_told_and_asked(core):
    told = core.commands.run("data.about", path="a.csv")
    assert told["rows"] == 3 and [column["name"] for column in told["columns"]] == ["station", "speed"] and told["columns"][1]["mean"] == "2.5"
    assert list(told["first_rows"][0]) == ["Paris", "1.5"] and "tables" not in told and "cut" not in told
    said = core.commands.run("data.query", path="a.csv", sql="select station, avg(speed) as mean from data group by station order by station")
    assert said == {"columns": ["station", "mean"], "rows": [["Lyon", 2.5], ["Paris", 2.5]]}
    assert core.commands.run("data.query", path="a.csv", sql="select * from data", most=2)["more"] == "There are more than these 2 rows"
    json.dumps([told, said])


def test_a_science_file_tells_its_variables(core, monkeypatch):
    speed = Variable("speed", "CDF_FLOAT", [10, 3], "km/s", "Of the wind", "Epoch", "", False, True)
    monkeypatch.setattr(science_file, "contents", lambda root, path: Contents([speed], {"Mission": "ACE"}))
    told = core.commands.run("data.about", path="b.cdf")
    assert told["variables"][0]["shape"] == [10, 3] and told["about"] == {"Mission": "ACE"}
    with pytest.raises(Exception, match="for a program to read"):
        core.commands.run("data.query", path="b.cdf", sql="select 1")


@pytest.mark.parametrize("path", ["../out.csv", "none.csv", "/etc/passwd"])
def test_only_files_of_the_project_are_read(core, path):
    with pytest.raises(Exception, match="no file"):
        core.commands.run("data.about", path=path)
