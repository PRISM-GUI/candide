import threading
import time

import duckdb
import psutil
import pytest

from candide.core.facts import Fact, Facts
from candide.core.location import Location, Position, Range


def location(path="a.py", line=0, char=0):
    return Location(path, Range(Position(line, char), Position(line, char + 1)))


def fact(
    source="lsp",
    path="a.py",
    kind="diagnostic",
    version=None,
    message="",
    value=None,
    data=None,
):
    return Fact(kind, location(path), source, version, message, value, data)


def test_replace_swaps_one_sources_facts_for_one_file():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(source="lsp", message="old")])
    facts.replace("git", "a.py", [fact(source="git", message="blame")])
    facts.replace("lsp", "b.py", [fact(source="lsp", path="b.py")])

    facts.replace("lsp", "a.py", [fact(source="lsp", message="new")])

    assert {(f.source, f.message) for f in facts.of("a.py")} == {
        ("git", "blame"),
        ("lsp", "new"),
    }
    assert [f.kind for f in facts.of("b.py")] == ["diagnostic"]


def test_facts_keep_their_version():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(version=7)])

    assert facts.of("a.py")[0].version == 7


def test_query_returns_rows_as_dicts():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(), fact(message="second")])

    assert facts.query("select count(*) as n from facts") == [{"n": 2}]


def test_a_decimal_of_a_query_is_a_plain_number():
    (row,) = Facts(None).query("select 1.5 as a, 2 as b")
    assert row == {"a": 1.5, "b": 2} and type(row["a"]) is float


def test_query_refuses_writes():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact()])

    with pytest.raises(PermissionError):
        facts.query("DROP TABLE facts")
    assert facts.of("a.py")


def test_a_file_database_also_refuses_writes(tmp_path):
    facts = Facts(tmp_path / "f.duckdb")
    facts.replace("lsp", "a.py", [fact()])

    with pytest.raises(PermissionError):
        facts.query("delete from facts")
    assert facts.of("a.py")


def test_query_cannot_read_a_file():
    facts = Facts(None)

    with pytest.raises(duckdb.PermissionException):
        facts.query("select * from read_text('/etc/hostname')")


def test_query_cannot_list_a_directory():
    facts = Facts(None)

    with pytest.raises(duckdb.PermissionException):
        facts.query("select * from glob('/etc/*')")


def test_observers_hear_the_changed_path():
    facts = Facts(None)
    seen = []
    unsubscribe = facts.observe(seen.append)

    facts.replace("lsp", "a.py", [fact()])
    assert seen == ["a.py"]

    unsubscribe()
    facts.replace("lsp", "b.py", [fact(path="b.py")])
    assert seen == ["a.py"]


def test_facts_survive_a_reopen(tmp_path):
    database = tmp_path / "f.duckdb"
    facts = Facts(database)
    facts.replace("lsp", "a.py", [fact(version=3, message="still here")])
    facts.close()

    reopened = Facts(database)

    assert [(f.version, f.message) for f in reopened.of("a.py")] == [(3, "still here")]
    with pytest.raises(duckdb.PermissionException):
        reopened.query("select * from read_text('/etc/hostname')")
    reopened.close()


def test_query_can_be_taken_as_a_dataframe():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(value=1.5)])

    frame = facts.to_pandas("select value from facts")

    assert frame["value"].tolist() == [1.5]


def test_concurrent_replace_and_query():
    facts = Facts(None)
    facts.replace("test", "a.py", [fact(source="test")])
    stop = threading.Event()
    errors = []

    def writer():
        index = 0
        try:
            while not stop.is_set():
                facts.replace(
                    "test",
                    "a.py",
                    [fact(source="test", message=str(index)) for _ in range(3)],
                )
                index += 1
        except Exception as error:
            errors.append(error)

    def reader():
        try:
            for _ in range(300):
                count = facts.query("select count(*) as n from facts")[0]["n"]
                if count not in (1, 3):
                    errors.append(count)
        except Exception as error:
            errors.append(error)

    writing = threading.Thread(target=writer)
    reading = threading.Thread(target=reader)
    writing.start()
    reading.start()
    reading.join()
    stop.set()
    writing.join()

    assert errors == []


def test_observers_are_isolated_from_each_other():
    facts = Facts(None)
    seen = []

    def explode(path):
        raise RuntimeError("boom")

    facts.observe(explode)
    facts.observe(seen.append)

    facts.replace("lsp", "a.py", [fact()])

    assert seen == ["a.py"]


def test_clear_drops_only_that_sources_facts():
    facts = Facts(None)
    facts.replace("lsp:python", "a.py", [fact(source="lsp:python")])
    facts.replace("git", "a.py", [fact(source="git")])

    told = []
    facts.observe(told.append, kinds=("diagnostic",))
    facts.clear("lsp:python")

    assert [f.source for f in facts.of("a.py")] == ["git"]
    assert told == ["a.py"]  # else what was shown would stay


def test_replacing_with_no_facts_only_clears_the_file():
    facts = Facts(None)
    facts.replace("lsp:python", "a.py", [fact(source="lsp:python")])

    facts.replace("lsp:python", "a.py", [])

    assert facts.of("a.py") == []


def test_replace_source_swaps_all_its_files_and_tells_each_one():
    facts = Facts(None)
    facts.replace("build", "a.c", [fact(source="build", path="a.c", message="old")])
    facts.replace("build", "b.c", [fact(source="build", path="b.c", message="old")])
    facts.replace("lsp", "a.c", [fact(source="lsp", path="a.c", message="kept")])
    told = []
    facts.observe(told.append)

    facts.replace_source("build", {"c.c": [fact(source="build", path="c.c", message="new")]})

    assert sorted(told) == ["a.c", "b.c", "c.c"]
    assert [f.message for f in facts.of("a.c")] == ["kept"]
    assert facts.of("b.c") == []
    assert [f.message for f in facts.of("c.c")] == ["new"]


def test_a_recorded_run_stays_when_the_latest_facts_change():
    facts = Facts(None)
    first = facts.record("build", [fact(message="old", data={"severity": "warning"})], commit="abc", seconds=2.0)
    second = facts.record("build", [], complete=False, ok=False)
    facts.replace("lsp", "a.py", [])

    assert (first, second) == (1, 2)
    assert facts.query("select run, message, severity, commit_id from diagnostic_history") == [
        {"run": 1, "message": "old", "severity": "warning", "commit_id": "abc"}
    ]
    assert facts.query("select run, complete, ok, seconds from runs order by run") == [
        {"run": 1, "complete": True, "ok": True, "seconds": 2.0},
        {"run": 2, "complete": False, "ok": False, "seconds": None},
    ]


def test_a_snapshot_copies_every_current_fact():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(message="one")])
    facts.replace("git", "b.py", [fact(source="git", path="b.py", message="two")])
    facts.snapshot("abc")
    facts.replace("lsp", "a.py", [])

    rows = facts.query("select message, source from fact_history order by message")
    assert rows == [{"message": "one", "source": "lsp"}, {"message": "two", "source": "git"}]


def test_the_history_survives_a_restart(tmp_path):
    facts = Facts(tmp_path / "f.duckdb")
    facts.record("build", [fact()])
    facts.close()

    again = Facts(tmp_path / "f.duckdb")
    assert again.record("build", []) == 2
    assert again.query("select count(*) as n from fact_history") == [{"n": 1}]


def test_a_run_that_cannot_be_written_leaves_nothing_behind():
    facts = Facts(None)
    with pytest.raises(Exception):
        facts.record("build", [fact(value="not a number")])

    assert facts.query("select count(*) as n from runs") == [{"n": 0}]
    assert facts.record("build", [fact()]) == 1


def test_observers_hear_of_each_run():
    facts = Facts(None)
    told = []
    stop = facts.observe_runs(told.append)
    facts.record("build", [])
    facts.snapshot()
    stop()
    facts.record("build", [])

    assert told == [1, 2]


def test_an_observer_hears_only_of_the_kinds_it_asks_for():
    facts, told = Facts(None), []
    facts.observe(told.append, kinds=("diagnostic",))
    facts.replace("imports", "a.py", [fact(source="imports", kind="uses")])
    assert told == []
    facts.replace("lsp", "a.py", [fact()])
    facts.replace("lsp", "a.py", [])  # one that is gone is news too
    assert told == ["a.py", "a.py"]
    facts.replace("lsp", "a.py", [])
    assert told == ["a.py", "a.py"]


def test_the_facts_of_many_files_are_read_at_once():
    facts = Facts(None)
    facts.replace_files("lsp", {name: [fact(path=name, message=name)] for name in ("a.py", "b.py", "c.py")})
    facts.replace("imports", "a.py", [fact(source="imports", kind="uses")])
    found = facts.of_files(["a.py", "b.py", "d.py"], "diagnostic")
    assert {path: [f.message for f in each] for path, each in found.items()} == {"a.py": ["a.py"], "b.py": ["b.py"], "d.py": []}
    assert facts.of_files([], "diagnostic") == {}


def test_thousands_of_files_are_replaced_in_no_time():
    facts, names = Facts(None), [f"src/{i}.hpp" for i in range(5000)]
    began = time.process_time()
    facts.replace_files("imports", {name: [fact("imports", name, "uses")] * 5 for name in names})
    facts.replace_files("imports", {name: [fact("imports", name, "uses")] for name in names})
    assert time.process_time() - began < 3
    assert facts.query("select count(*) as n from facts") == [{"n": 5000}]


def test_a_file_is_read_while_another_thread_writes():
    facts = Facts(None)
    facts.replace("lsp", "a.py", [fact(message="old")])
    with facts._lock, facts._transaction():  # as a write in progress holds them
        facts._connection.execute("delete from facts")
        found = []
        reader = threading.Thread(target=lambda: found.extend([*facts.of("a.py"), *facts.of_files(["a.py"], "diagnostic")["a.py"]]))
        reader.start()
        reader.join(5)
        assert [each.message for each in found] == ["old", "old"]
    assert facts.of("a.py") == []


def test_the_oldest_runs_are_forgotten_when_a_project_opens(tmp_path, monkeypatch):
    monkeypatch.setattr("candide.core.facts._MOST_KEPT", 10)
    monkeypatch.setattr("candide.core.facts._LAST_RUNS", 2)
    facts = Facts(tmp_path / "facts.duckdb")
    facts.replace("lsp", "a.py", [fact()])
    rare = facts.record("rare", [fact()])
    kept = facts.snapshot()
    runs = [facts.record("tests", [fact(), fact(), fact()]) for _ in range(6)]
    facts.close()

    again = Facts(tmp_path / "facts.duckdb")
    left = "select distinct run from {} order by run"
    for table in ("runs", "fact_history"):
        assert [row["run"] for row in again.query(left.format(table))] == [rare, kept, *runs[-3:]]
    assert again.record("tests", []) == runs[-1] + 1
    again.close()


def test_an_open_project_does_not_start_a_thread_for_each_processor():
    process = psutil.Process()
    before = process.num_threads()
    facts = Facts(None)
    started = process.num_threads() - before
    facts.close()
    assert started <= 4
