import threading
import time

import duckdb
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

    facts.clear("lsp:python")

    assert [f.source for f in facts.of("a.py")] == ["git"]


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
