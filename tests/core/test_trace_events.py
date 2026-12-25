import json

import pytest

from candide.core import profiles
from candide.core.trace_events import folded, is_trace


def _lines(*events):
    return folded(json.dumps({"traceEvents": list(events)}).encode()).splitlines()


def _whole(name, start, length, **more):
    return {"ph": "X", "pid": 1, "tid": 2, "name": name, "ts": start, "dur": length, **more}


def test_calls_in_one_another_count_once():
    assert _lines(_whole("draw", 0, 100), _whole("text", 10, 30), _whole("text", 50, 10)) == [
        "thread 2;draw 60.000", "thread 2;draw;text 40.000",
    ]


def test_what_prism_trace_writes():
    place = {"function": "f", "file": "src/a.cpp", "line": 12}
    lines = _lines(
        {"ph": "B", "name": "layout", "pid": 1, "tid": 7, "ts": 0, "args": place},
        {"ph": "i", "s": "t", "name": "frame", "pid": 1, "tid": 7, "ts": 3},
        {"ph": "E", "name": "layout", "pid": 1, "tid": 7, "ts": 10},
        {"ph": "C", "name": "heap", "pid": 1, "tid": 7, "ts": 11, "args": {"value": 3}},
        {"ph": "B", "name": "cut", "pid": 1, "tid": 7, "ts": 20},
        {"ph": "E", "name": "never begun", "pid": 1, "tid": 7, "ts": 25},
        {"ph": "M", "name": "thread_name", "pid": 1, "tid": 7, "ts": 0, "args": {"name": "ren;der"}},
    )
    assert lines == ["ren,der;layout (src/a.cpp:12) 10.000", "ren,der;cut 5.000"]
    read = profiles.read("\n".join(lines), "t", unit="s", per_unit=1e6, threads=True)
    assert [(row.function.name, row.function.path, row.function.line) for row in read.rows] == [("layout", "src/a.cpp", 12), ("cut", "", 0)]


def test_what_clang_writes():
    header = {"cat": "Source", "pid": 1, "tid": 2, "name": "Source", "id": 0}
    lines = _lines(
        _whole("Frontend", 0, 100),
        _whole("ParseClass", 10, 5, args={"detail": "std::pair<int; char>"}),
        # read when a parse looked one word ahead: it starts in the parse and outlasts it
        {**header, "ph": "b", "ts": 14, "args": {"detail": "/usr/lib/../include/vector"}},
        {**header, "ph": "e", "ts": 74},
        _whole("CheckConstraint", 80, 10, args={"detail": "</usr/include/new:212:68 <Spelling=x>>"}),
        {"ph": "X", "pid": 1, "tid": 9, "name": "Total Frontend", "ts": 0, "dur": 100},
    )
    assert sorted(lines) == [
        "thread 2;Frontend 26.000",
        "thread 2;Frontend;CheckConstraint (/usr/include/new:212) 10.000",
        "thread 2;Frontend;ParseClass std::pair<int, char> 4.000",
        "thread 2;Frontend;ParseClass std::pair<int, char>;vector (/usr/include/vector:1) 1.000",
        "thread 2;Frontend;vector (/usr/include/vector:1) 59.000",
    ]


def test_a_list_of_events_and_events_that_say_nonsense():
    good = _whole("a", 0, 5)
    odd = [_whole("b", "x", 5), _whole("c", float("nan"), 1), _whole("d", 1, 10**400), {"ph": []}, 3, None, _whole("e", True, 1), {"ph": "E"}]
    assert folded(json.dumps([good, *odd]).encode()).splitlines() == ["thread 2;a 5.000"]


@pytest.mark.parametrize("data", [b"", b"{", b"3", b'{"a": 1}', b"[" * 100_000, b"\xff\xfe"])
def test_what_is_no_recording(data):
    with pytest.raises(ValueError):
        folded(data)


def test_a_recording_is_known_from_its_start():
    assert is_trace(b'{"traceEvents": [') and is_trace(b'[ {"name": "a", "ph": "X"')
    assert not is_trace(b'{"name": "package"}') and not is_trace(b"[1, 2]")


def test_many_steps_under_way_at_once_stay_small():
    lines = _lines(*(_whole(f"s{n}", n, 10**6) for n in range(3000)))
    assert max(line.count(";") for line in lines) <= 200
