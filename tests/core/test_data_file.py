import math
import os
import time

import duckdb
import pytest

from candide.core import data_file
from candide.core.data_file import DataError, DataFile, Points

SPEEDS = "time,speed,\"a \"\"b\"\"\",note\n2025-01-01 00:00:00,400.5,1,calm\n2025-01-01 01:00:00,,2,\n2025-01-01 02:00:00,712.25,3,fast\n"


@pytest.fixture
def speeds(tmp_path):
    (tmp_path / "a.csv").write_text(SPEEDS)
    file = DataFile(tmp_path / "a.csv")
    yield file
    file.close()


def test_the_columns_and_the_rows_as_text(speeds):
    assert [(column.name, column.is_number, column.is_time) for column in speeds.columns] == [
        ("time", False, True), ("speed", True, False), ('a "b"', True, False), ("note", False, False)
    ]
    assert speeds.count == 3 and not speeds.cut
    assert speeds.rows(1, 5) == [("2025-01-01 01:00:00", "", "2", ""), ("2025-01-01 02:00:00", "712.25", "3", "fast")]


def test_only_the_rows_asked_for_and_in_the_order_asked(speeds):
    assert speeds.where("speed > 500") == 1 and speeds.rows(0, 9)[0][3] == "fast"
    assert speeds.where("order by speed desc nulls last") == 3 and [row[1] for row in speeds.rows(0, 3)] == ["712.25", "400.5", ""]
    assert speeds.where("note = 'calm' order by time;") == 1
    with pytest.raises(DataError, match="speeed"):
        speeds.where("speeed > 3")
    assert speeds.count == 1  # as before
    assert speeds.where(" ") == 3


def test_rows_in_the_order_of_a_column(speeds):
    assert speeds.order(1, False) == [0, 2, 1] and speeds.order(1, True) == [2, 0, 1]


def test_the_points_of_a_plot(speeds, monkeypatch):
    x, (speed, other), among = speeds.points(None, ["speed", 'a "b"'])
    assert (x, other, among) == ([0, 1, 2], [1, 2, 3], 1)
    assert speed[0] == 400.5 and math.isnan(speed[1])
    assert speeds.points("time", ["speed"]).x[1] - speeds.points("time", ["speed"]).x[0] == 3600
    monkeypatch.setattr(data_file, "MOST_POINTS", 2)
    assert speeds.points(None, ['a "b"']) == Points([0, 2], [[1, 3]], 3)
    speeds.where("speed > 9000")
    assert speeds.points(None, ["speed"]) == Points([], [[]], 1)


@pytest.mark.parametrize("name", ["data[1].csv", "data[12].csv", "data*.csv", "data?.csv"])
def test_a_name_is_never_a_pattern_of_names(tmp_path, name):
    if os.name == "nt" and set(name) & set("*?"):
        pytest.skip("no such name on Windows")
    (tmp_path / "data1.csv").write_text("a\n1\n")
    (tmp_path / name).write_text("a\n2\n")
    data = DataFile(tmp_path / name)
    assert data.rows(0, 9) == [("2",)]
    data.close()


def test_what_is_typed_reads_no_other_file(speeds, tmp_path):
    (tmp_path / "secret.csv").write_text("a\n1\n")
    for condition in (f"speed in (select a from read_csv('{tmp_path}/secret.csv'))", "1=1; copy data to 'out.csv'", "1=1; set enable_external_access = true"):
        with pytest.raises(DataError):
            speeds.where(condition)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["a.csv", "secret.csv"]


def test_other_formats_and_files_that_are_none(tmp_path):
    (tmp_path / "a.jsonl").write_text('{"a": 1, "b": "x"}\n{"a": 2, "b": "y"}\n')
    assert DataFile(tmp_path / "a.jsonl").rows(0, 2) == [("1", "x"), ("2", "y")]
    duckdb.sql("select 7 as a").write_parquet(str(tmp_path / "a.parquet"))
    assert DataFile(tmp_path / "a.parquet").rows(0, 2) == [("7",)]
    (tmp_path / "b.parquet").write_text("no")
    with pytest.raises(DataError):
        DataFile(tmp_path / "b.parquet")


def test_the_start_of_a_file_with_too_many_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(data_file, "MOST_ROWS", 2)
    (tmp_path / "a.csv").write_text("a\n1\n2\n3\n")
    file = DataFile(tmp_path / "a.csv")
    assert file.cut and file.count == 2


def test_a_page_of_a_long_file_comes_at_once(tmp_path):
    duckdb.sql("select i as a, sin(i) as b, 'row ' || i as c from range(500000) t(i)").write_csv(str(tmp_path / "a.csv"))
    file = DataFile(tmp_path / "a.csv")
    file.where("a % 2 = 0")
    started = time.perf_counter()
    assert file.rows(200_000, 200)[0][2] == "row 400000"
    assert time.perf_counter() - started < 0.5


def test_of_too_many_rows_the_lowest_and_the_highest_are_drawn(tmp_path, monkeypatch):
    monkeypatch.setattr(data_file, "MOST_POINTS", 100)
    path = tmp_path / "long.csv"
    values = {37: "9", 512: "-4", 700: "nan", **{row: "" for row in range(800, 830)}}
    path.write_text("t,a,b\n" + "".join(f"{row},{values.get(row, 0)},{row}\n" for row in range(1000)))
    file = data_file.DataFile(path)
    try:
        points = file.points("t", ["a", "b"])
        a = dict(zip(points.x, points.y[0]))
        assert len(points.x) <= 100 and points.among == 40 and a[37] == 9 and a[512] == -4
        assert points.x == sorted(points.x) and any(a[x] != a[x] for x in a if 800 <= x < 830)
        assert (points.y[1][0], points.y[1][-1]) == (0, 999)
    finally:
        file.close()


def test_many_columns_make_a_grid(tmp_path, monkeypatch):
    (tmp_path / "a.csv").write_text("a,b\n1,2\n3,\n5,6\n7,8\n")
    file = DataFile(tmp_path / "a.csv")
    cells, among = file.grid(["a", "b"])
    assert among == 1 and cells.shape == (4, 2)
    assert cells.tolist()[0] == [1, 2] and cells[1, 1] != cells[1, 1]
    monkeypatch.setattr(data_file, "MOST_CELLS", 4)
    cells, among = file.grid(["a", "b"])
    assert among == 2 and cells.tolist() == [[1, 2], [5, 6]]
    file.where("a > 100")
    assert file.grid(["a", "b"]).cells is None


def test_the_columns_are_summed_up(speeds):
    time_, speed, _b, note = speeds.summary()
    assert speed == {"name": "speed", "type": "DOUBLE", "least": "400.5", "most": "712.25", "mean": "556.375", "missing_percent": pytest.approx(33.33, abs=0.01)}
    assert time_["least"].startswith("2025-01-01 00:00") and "mean" not in note


def test_a_question_in_sql_has_its_answer(speeds):
    asked = "select note, speed, time, 1/0 as none from data where speed is not null order by speed desc"
    columns, rows, is_all = speeds.ask(asked, 1)
    assert (columns, rows, is_all) == (["note", "speed", "time", "none"], [["fast", 712.25, "2025-01-01 02:00:00", "inf"]], False)
    assert speeds.ask("select count(*), 'x' || chr(10) from data", 5) == (["count_star()", "('x' || chr(10))"], [[3, "x\n"]], True)


@pytest.mark.parametrize("asked", ["", "drop table data", "select 1; select 2", "copy data to 'b.csv'", "select * from 'a.csv'", "select * from read_csv('a.csv')", "selec 1", "attach 'x.db'", "set threads = 1"])
def test_a_question_is_one_select_about_this_table(speeds, asked, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(DataError):
        speeds.ask(asked, 5)
    assert speeds.count == 3 and not (tmp_path / "b.csv").exists() and speeds.ask("select 1", 5)[1] == [[1]]


def test_a_question_that_takes_too_long_is_stopped(speeds, monkeypatch):
    monkeypatch.setattr(data_file, "_SECONDS", 0.2)
    with pytest.raises(DataError, match="not done in"):
        speeds.ask("select count(*) from range(1000000000) a, range(1000000000) b where a.range * b.range = 7", 5)
    assert speeds.ask("select 1", 5)[1] == [[1]]
