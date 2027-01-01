import datetime

import pytest

from candide.core.charts import (
    BUILT_IN, MOST_BARS, Chart, ChartsError, bars, labels, layered, numeric_columns, read_charts,
    series, spans, summary, table, unit, widths,
)
from candide.core.facts import Fact, Facts
from candide.core.location import Location, Position, Range

AT = Range(Position(0, 0), Position(0, 0))


def _test(name, seconds, result="OK"):
    return Fact("test", Location("meson.build", AT), "meson.test", None, result, seconds, {"name": name})


def _compile(path, seconds):
    return Fact("compile", Location(path, AT), "meson.build", None, value=seconds)


def _warning(path):
    return Fact("diagnostic", Location(path, AT), "meson.build", None, "unused", data={"severity": "warning"})


CHARTS = layered(read_charts(BUILT_IN), [])


def _rows(facts, name, key=None):
    return facts.query(CHARTS[name].sql, None if key is None else {"key": key})


@pytest.mark.parametrize("name", CHARTS)
def test_every_built_in_chart_runs_on_an_empty_history_and_names_real_columns(name):
    chart, facts = CHARTS[name], Facts(None)
    parameters = {"key": "a"} if chart.hidden else None
    assert facts.query(chart.sql, parameters) == []
    columns = {row["column_name"] for row in _described(facts, chart, parameters)}
    assert set(chart.y) <= columns
    assert not chart.open or chart.open in columns
    assert not chart.line or chart.line in columns
    assert (chart.start in columns) == (chart.kind == "timeline")
    assert chart.reads in {"", "churn", "notes", "sizes", "binaries"}
    assert not chart.detail or CHARTS[chart.detail].hidden


def _described(facts, chart, parameters):
    cursor = facts._connection.execute(chart.sql, parameters)
    return [{"column_name": column[0]} for column in cursor.description]


def test_warnings_count_only_full_builds_and_a_clean_one_is_zero():
    facts = Facts(None)
    facts.record("meson.build", [_warning("a.c"), _warning("b.c"), _compile("a.c", 1.0)], seconds=3.0)
    facts.record("meson.build", [_warning("a.c")], complete=False)
    facts.record("meson.build", [_compile("a.c", 1.0)], seconds=3.0)
    assert [row["warnings"] for row in _rows(facts, "Warnings per full build")] == [2, 0]


def test_compile_times_show_the_latest_slowest_first():
    facts = Facts(None)
    facts.record("meson.build", [_compile("a.c", 1.0), _compile("b.c", 2.0)])
    facts.record("meson.build", [_compile("a.c", 5.0)], complete=False)
    rows = _rows(facts, "Compile time per file")
    assert [(row["path"], row["seconds"], row["builds"]) for row in rows] == [("a.c", 5.0, 2), ("b.c", 2.0, 1)]
    assert [(row["before"], round(row["share %"], 1)) for row in rows] == [(1.0, 71.4), (None, 28.6)]
    assert [row["seconds"] for row in _rows(facts, "Compile time of one file", "a.c")] == [1.0, 5.0]


def test_a_test_that_got_slower_and_one_that_fails_now_and_then():
    facts = Facts(None)
    for slow, result in ((1.0, "OK"), (1.1, "FAIL"), (3.0, "OK")):
        facts.record("meson.test", [_test("slow", slow), _test("flaky", 1.0, result), _test("same", 1.0)])
    assert [row["name"] for row in _rows(facts, "Tests that got slower")] == ["slow"]
    (flaky,) = _rows(facts, "Tests that fail now and then")
    assert flaky == {"name": "flaky", "failures": 1, "runs": 3}
    assert [row["failed"] for row in _rows(facts, "Failed tests")] == [0, 1, 0]


def test_snapshots_without_a_problem_count_zero():
    facts = Facts(None)
    facts.replace("meson.build", "a.c", [_warning("a.c")])
    facts.snapshot()
    facts.replace("meson.build", "a.c", [])
    facts.snapshot()
    assert [row["problems"] for row in _rows(facts, "Problems per snapshot")] == [1, 0]


def test_a_line_skips_a_missing_value():
    rows = [{"s": 1.0}, {"s": None}, {"s": 2}]
    assert series(Chart(name="n", sql="", y=("s",)), rows) == [([1.0, 3.0], [1.0, 2.0])]
    assert series(Chart(name="n", sql="", kind="rows", y=("s",)), rows) == []


def test_a_querys_own_plot_takes_its_number_columns():
    assert numeric_columns([{"path": "a", "n": 1, "ok": True, "s": 0.5}]) == ("n", "s")
    assert numeric_columns([]) == ()


def test_a_number_column_is_kept_when_the_first_row_has_no_value():
    rows = [{"path": "a.c", "seconds": None}, {"path": "b.c", "seconds": 2.0}]
    assert numeric_columns(rows) == ("seconds",)


def test_a_row_reads_as_one_line():
    row = {"taken": datetime.datetime(2026, 12, 22, 9, 5), "commit": "0123456789ab", "seconds": 1.23456, "result": "OK"}
    assert labels([row, {"path": "a.c", "seconds": 1234.5, "commit": ""}]) == [
        "2026-12-22 09:05  \u00b7  01234567  \u00b7  seconds 1.23  \u00b7  OK",
        "a.c  \u00b7  seconds 1234",
    ]


def test_a_table_has_the_columns_as_titles():
    assert table([{"path": "a.c", "share %": 12.345, "before": None}]) == (
        ["Path", "Share %", "Before"], [["a.c", "12.3", ""]]
    )
    assert table([]) == ([], [])


def test_the_numbers_of_a_column_show_the_same_decimals():
    rows = [{"seconds": value, "runs": 3} for value in (2.61, 2.6, 2.0)]
    assert table(rows)[1] == [["2.61", "3"], ["2.60", "3"], ["2.00", "3"]]
    assert table([{"s": 0.000012}, {"s": 145.2}, {"s": None}])[1] == [["0.00"], ["145.20"], [""]]
    assert table([{"s": 0.000012}])[1] == [["0.000012"]]


def test_a_chart_that_adds_up_says_its_total_and_what_the_largest_make():
    chart = Chart(name="n", sql="", kind="bars", y=("seconds",), total=True)
    assert summary(chart, [{"seconds": 1.0}] * 2) == "2 rows, 2 seconds in all"
    assert summary(chart, [{"seconds": 1.0}]) == "1 row, 1 seconds in all"
    assert summary(chart, [{"seconds": 9.0}] * 10 + [{"seconds": 1.0}] * 10) == (
        "20 rows, 100 seconds in all; the 10 largest make 90 %"
    )
    assert summary(chart, [{"seconds": 0.0}]) == ""
    assert summary(chart.model_copy(update={"total": False}), [{"seconds": 1.0}]) == ""


@pytest.mark.parametrize("text", ["[[chart]\n", '[[chart]]\nname = "x"\n', '[[chart]]\nname="x"\nsql="s"\nkind="pie"\n', "chart = 3\n"])
def test_a_broken_charts_file_says_which(tmp_path, text):
    file = tmp_path / "charts.toml"
    file.write_text(text)
    with pytest.raises(ChartsError, match="charts.toml"):
        read_charts(file)


def test_coverage_over_time_and_the_files_with_the_most_lines_not_run():
    facts = Facts(None)
    kept = [Fact("coverage", Location(path, AT), "pytest", None, value=50.0, data={"covered": ran, "missed": missed})
            for path, ran, missed in (("a.py", 3, 1), ("b.py", 0, 4))]
    facts.record("pytest", kept)
    facts.record("pytest", kept[:1], complete=False)
    assert [(row["percent"], row["files"]) for row in _rows(facts, "Test coverage, Python")] == [(37.5, 2)]
    assert _rows(facts, "Test coverage, the build's tests") == []
    now = {path: [Fact("coverage", Location(path, AT), "pytest.coverage", None, value=50.0,
                       data={"covered": [0], "missed": missed})] for path, missed in (("a.py", [1]), ("b.py", [1, 2]))}
    facts.replace_source("pytest.coverage", now)
    rows = _rows(facts, "Lines no test ran, per file")
    assert rows == [{"path": "b.py", "missed": 2, "covered %": 50.0}, {"path": "a.py", "missed": 1, "covered %": 50.0}]


def test_a_bar_has_the_name_of_its_row_and_one_without_a_value_is_left_out():
    chart = Chart(name="n", sql="", kind="bars", y=("seconds",))
    rows = [{"path": "a.c", "seconds": 2}, {"path": "b.c", "seconds": None}, {"path": "c.c", "seconds": 0.5}]
    assert bars(chart, rows) == (["a.c", "c.c"], [2.0, 0.5], [0, 2]) and unit(chart) == "s"
    assert series(chart, rows) == [] and bars(chart, []) == ([], [], [])
    assert len(bars(chart, rows[:1] * 5000).names) == MOST_BARS


def test_what_went_on_at_once_is_in_lanes_of_its_own():
    chart = Chart(name="n", sql="", kind="timeline", start="start", y=("seconds",))
    steps = [("a", 0, 3), ("b", 0, 1), ("c", 1, 1), ("lost", None, 1), ("d", 2.5, 1), ("e", 3, 1)]
    shown = spans(chart, [{"path": name, "start": start, "seconds": seconds} for name, start, seconds in steps])
    assert shown.names == ["a", "b", "c", "d", "e"] and shown.lanes == [0, 1, 1, 1, 0]
    assert shown.ends == [3, 1, 2, 3.5, 4] and shown.rows == [0, 1, 2, 4, 5]
    assert shown.lane_names == ("a", "b")  # each row named by what began there, never numbered


def test_a_column_of_long_words_is_wider_within_reason():
    assert widths([["a", "short", "x" * 20], ["b", "", "x" * 30]]) == [0.0, 0.0, 210.0]
    assert widths([["x" * 500]]) == [360.0] and widths([]) == []
