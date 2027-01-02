"""Logs of any format: each of ours reads its examples and is the one found for them; then entries, bars, patterns."""

import datetime
import gzip
import os
import pathlib
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest

from candide.core import log_file
from candide.core.extensions import read_all
from candide.core.log_file import PLAIN, LogError, LogFile, Wanted, is_log
from candide.core.log_format import LogFormat, make

FORMATS, _ = read_all("logs", make)
AT = datetime.datetime(2027, 1, 1, 16, 3, 21)


def read(tmp_path, *lines, formats=FORMATS, ending="\n"):
    path = tmp_path / "a.log"
    path.write_bytes(ending.join([*lines, ""]).encode())
    return LogFile(path, formats)


@pytest.mark.parametrize("name", sorted(FORMATS))
def test_a_format_is_found_by_its_examples_and_reads_all_of_them(tmp_path, name):
    log = read(tmp_path, *FORMATS[name].examples)
    assert log.format == name
    rows = log.rows(0, 10)
    assert len(rows) == len(FORMATS[name].examples)
    assert all(row.message for row in rows)
    assert any(row.at for row in rows), rows


@pytest.mark.parametrize(("name", "at", "level", "source", "message"), [
    ("python", AT.replace(microsecond=512000), "warning", "net.link", "connection to 10.0.0.3 lost after 120 ms"),
    ("kubernetes", AT.replace(microsecond=512345), "error", "reflector.go", "watch closed"),
    ("web", AT, "warning", "", '"GET /a HTTP/1.1"'),
    ("json", AT, "error", "net", "no answer"),
    ("logfmt", AT, "warning", "tsdb", "no answer"),
    ("zephyr", datetime.datetime(1970, 1, 1, 0, 0, 1, 204511), "warning", "bt_hci", "no answer"),
    ("esp_idf", datetime.datetime(1970, 1, 1, 0, 0, 1, 204000), "warning", "wifi", "no answer from the access point"),
])
def test_what_an_example_says(tmp_path, name, at, level, source, message):
    row = read(tmp_path, FORMATS[name].examples[0]).rows(0, 1)[0]
    if name == "kubernetes":  # no year in it: the file's
        at = at.replace(year=datetime.date.today().year)
    assert row == (1, at, level, source, message)


def test_a_traceback_belongs_to_the_entry_above_and_lines_keep_their_number(tmp_path):
    log = read(tmp_path, "2027-01-01 16:03:21 ERROR a: broke", "Traceback:", "", '  File "x, y"', "2027-01-01 16:03:22 INFO a: on", ending="\r\n")
    assert [(row.line, row.message) for row in log.rows(0, 9)] == [(1, "broke"), (5, "on")]
    assert log.text(1).splitlines()[1:] == ["Traceback:", "", '  File "x, y"']
    assert (log.lines, log.entries) == (5, 2)


def test_bars_patterns_and_a_filter(tmp_path):
    lines = [f"2027-01-01 16:{n:02}:00 {'ERROR' if n % 10 == 0 else 'INFO'} net: 10.0.0.{n} lost after {n}.5 ms" for n in range(40)]
    log = read(tmp_path, *lines, "2027-01-01 16:40:00 WARNING net: bye")
    step, bars = log.bars(most=5)
    assert step == 600 and sum(bar.count for bar in bars) == 41
    assert [bar.count for bar in bars if bar.level == "error"] == [1, 1, 1, 1]
    assert [(p.text, p.count, p.level, p.first) for p in log.patterns()] == [("<ip> lost after <n> ms", 40, "error", 1), ("bye", 1, "warning", 41)]
    assert log.levels() == {"error": 4, "info": 36, "warning": 1}
    assert log.show(Wanted("LOST after 3\\d")) == 10 and sum(bar.count for bar in log.bars()[1]) == 10
    assert log.show(Wanted("after (")) == 0 and log.show(Wanted("10.5 ms")) == 1
    assert log.show(Wanted(level="warning")) == 5 and log.show(Wanted(level="error")) == 4
    assert log.show(Wanted("10.0.0.20", "error", "<ip> lost after <n> ms")) == 1 and log.rows(0, 9)[0].line == 21


def test_the_words_of_a_traceback_find_its_entry(tmp_path):
    log = read(tmp_path, "2027-01-01 16:03:21 ERROR a: broke", "KeyError: 'x'", "2027-01-01 16:03:22 INFO a: on")
    assert log.show(Wanted("keyerror")) == 1 and log.rows(0, 9)[0].message == "broke"


def test_rows_by_a_column(tmp_path):
    log = read(tmp_path, "2027-01-01 16:03:23 INFO b: y", "2027-01-01 16:03:21 ERROR a: z", "2027-01-01 16:03:22 DEBUG c: x")
    assert [log.order(field, False) for field in ("line", "at", "level", "source", "message")] == [[0, 1, 2], [1, 2, 0], [1, 0, 2], [1, 0, 2], [2, 0, 1]]
    assert log.order("level", True) == [2, 0, 1]


def _of_the_manual():
    manual = (pathlib.Path(__file__).parents[2] / "docs" / "manual" / "extending.md").read_text(encoding="utf-8")
    shown = manual.partition("## A log format\n")[2].partition("\n## ")[0].split("```toml\n")[1:]
    return [tomllib.loads(each.partition("```")[0]) for each in shown]


@pytest.mark.parametrize("said", _of_the_manual(), ids=lambda said: said["title"])
def test_the_formats_of_the_manual_work(tmp_path, said):
    row = read(tmp_path, *said["examples"], formats={"mine": make("mine", said)}).rows(0, 1)[0]
    assert row.at and row.level in ("warning", "error") and row.message.startswith("no ")


def test_entries_without_a_level_hide_none_and_come_last(tmp_path):
    log = read(tmp_path, "2027-01-01 16:03:21 ODD a: lost 1", "2027-01-01 16:03:22 ERROR a: lost 2", "2027-01-01 16:03:23 INFO a: lost 3")
    assert [(each.text, each.level) for each in log.patterns()] == [("lost <n>", "error")]
    assert log.order("level", False) == [1, 2, 0]


def test_a_quote_in_a_time(tmp_path):
    mine = make("mine", {"title": "Mine", "lines": ["{time:stamp} {message}"], "examples": ["2027-01-01 o'16:03 hot"],
                         "parts": {"stamp": {"pattern": r"\d{4}-\d\d-\d\d o'\d\d:\d\d", "time": "%Y-%m-%d o'%H:%M"}}})
    assert read(tmp_path, "2027-01-01 o'16:03 hot", formats={"mine": mine}).rows(0, 1)[0].at == AT.replace(second=0)


def test_an_entry_of_thousands_of_lines_is_cut(tmp_path):
    (tmp_path / "a.log").write_text("2027-01-01 16:03:21 ERROR a: broke\n" + "x\n" * 5000)
    log = LogFile(tmp_path / "a.log", FORMATS, "python")  # said by the user: one line of so many finds none
    assert log.entries == 1 and log.text(1).count("\n") == 1000 and log.text(1).endswith("and more lines")


def test_what_cannot_be_read_leaves_no_database_open(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(log_file.LogFile, "close", lambda self: made.append(self))
    (tmp_path / "a.log").write_text("x" * 100)
    monkeypatch.setattr(log_file, "MOST_BYTES", 10)
    with pytest.raises(LogError):
        LogFile(tmp_path / "a.log", FORMATS)
    assert len(made) == 1


def test_the_rows_are_read_while_another_part_is_chosen(tmp_path):
    """By the window's thread, as the worker answers a filter."""
    log = read(tmp_path, *[f"2027-01-01 16:03:{n % 60:02} {'ERROR' if n % 2 else 'INFO'} a: {n}" for n in range(3000)])
    with ThreadPoolExecutor(1) as worker:
        chosen = worker.submit(lambda: [log.show(Wanted(level=level)) for level in ("error", "") * 60])
        while not chosen.done():
            assert log.rows(0, 50) and log.order("message", True) and log.text(1)
        assert chosen.result()[:2] == [1500, 3000]


def test_a_log_known_by_its_name():
    assert all(map(is_log, ("a.log", "b/A.LOG", "a.log.1", "a.log.12.gz", "a.log.gz")))
    assert not any(map(is_log, ("a.logs", "log", "catalog", "a.log.txt", "a.gz")))


def test_each_line_is_an_entry_when_asked(tmp_path):
    path = tmp_path / "a.log"
    path.write_text("INFO:root:ready\nmore\n")
    assert LogFile(path, FORMATS, PLAIN).entries == 2


def test_colours_other_letters_and_no_known_format(tmp_path):
    assert read(tmp_path, "\x1b[31m2027-01-01 16:03:21 ERROR a: red\x1b[0m").rows(0, 1)[0].message == "red"
    path = tmp_path / "b.log"
    path.write_bytes("2027-01-01 16:03:21 ERROR a: caf\xe9\n".encode("latin-1"))
    assert LogFile(path, FORMATS).rows(0, 1)[0].message == "café"
    log = read(tmp_path, "hello", "world 12")
    assert log.format == "" and [row.message for row in log.rows(0, 9)] == ["hello", "world 12"] and log.bars() == (0.0, [])
    (tmp_path / "empty.log").write_bytes(b"")
    assert LogFile(tmp_path / "empty.log", FORMATS).entries == 0
    with pytest.raises(LogError):
        LogFile(tmp_path / "none.log", FORMATS)


def test_a_packed_log_is_read_up_to_the_most_a_log_may_have(tmp_path, monkeypatch):
    path = tmp_path / "a.log.gz"
    path.write_bytes(gzip.compress(b"2027-01-01 16:03:21 ERROR a: broke\n" * 1000))
    assert LogFile(path, FORMATS).entries == 1000
    monkeypatch.setattr(log_file, "MOST_BYTES", 10_000)
    assert path.stat().st_size < 10_000
    with pytest.raises(LogError, match="more than"):
        LogFile(path, FORMATS)
    (tmp_path / "b.log.gz").write_bytes(b"not packed")
    with pytest.raises(LogError):
        LogFile(tmp_path / "b.log.gz", FORMATS)


@pytest.mark.parametrize("name", ["a[12].log", "a*.log", "a?.log", "{a1,a2}.log"])
def test_a_name_is_never_a_pattern_of_names(tmp_path, name):
    if os.name == "nt" and set(name) & set("*?"):
        pytest.skip("no such name on Windows")
    for other in ("a1.log", "a2.log"):
        (tmp_path / other).write_text("another file\n")
    (tmp_path / name).write_text("this one\n")
    assert [row.message for row in LogFile(tmp_path / name, FORMATS).rows(0, 9)] == ["this one"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no such file here")
def test_what_is_not_a_file_is_refused(tmp_path):
    os.mkfifo(tmp_path / "a.log")
    with pytest.raises(LogError, match="not a file"):
        LogFile(tmp_path / "a.log", FORMATS)


def test_a_format_of_ones_own_in_four_lines(tmp_path):
    mine = make("mine", {
        "title": "Mine", "lines": ["{time:iso}|{level:sign}|{message}"], "examples": ["2027-01-01 16:03:21|!|hot"],
        "parts": {"sign": "[!?]"}, "levels": {"error": ["!"]},
    })
    assert read(tmp_path, "2027-01-01 16:03:21|!|hot", formats={"mine": mine}).rows(0, 1)[0].level == "error"


@pytest.mark.parametrize(("said", "why"), [
    ({"lines": ["{time:iso} {message}"], "examples": ["hello"]}, "does not read its example 'hello'"),
    ({"lines": ["{time:noon} {message}"], "examples": ["x"]}, "no part is named 'noon'"),
    ({"lines": ["{time:word} {message}"], "examples": ["x"]}, "'word' is not a time"),
    ({"lines": ["{level}"], "examples": ["x"]}, "no {message}"),
    ({"lines": ["{message}"], "examples": []}, "needs an example"),
    ({"lines": ["{message:x}"], "examples": ["x"], "parts": {"x": "(a)"}}, "(?:...)"),
    ({"examples": ["x"]}, "`lines` is for"),
])
def test_a_wrong_format_says_why(said, why):
    with pytest.raises(ValueError) as error:
        LogFormat.model_validate({"title": "Wrong", **said})
    assert why in str(error.value)
