import concurrent.futures
import pathlib
import threading

import pytest

from candide.core.code_model import Call, HierarchyItem, Symbol, Unavailable
from candide.core.location import Location, Position, Range
from candide.core.symbol_graph import SymbolGraph, answer_to_dict


def rng(line=0):
    return Range(Position(line, 0), Position(line, 1))


def loc(path, line=0):
    return Location(path, rng(line))


def item(name, path, line=0):
    return HierarchyItem(name, "function", loc(path, line))


def done(value=None, error=None):
    future = concurrent.futures.Future()
    if error:
        future.set_exception(error)
    else:
        future.set_result(value)
    return future


class FakeCode:
    def __init__(self, calls=(), symbols=(), error=None):
        self.calls = list(calls)
        self.symbols = list(symbols)
        self.error = error
        self.asked = 0
        self.pending = None

    def incoming_calls_async(self, where):
        self.asked += 1
        if self.pending is not None:
            return self.pending
        return done(self.calls, self.error)

    outgoing_calls_async = incoming_calls_async

    def supertypes_async(self, where):
        self.asked += 1
        return done([c.item for c in self.calls], self.error)

    subtypes_async = supertypes_async

    def document_symbols_async(self, path):
        self.asked += 1
        return done(self.symbols)


def make(tmp_path, code, stamps=None):
    stamps = {} if stamps is None else stamps
    graph = SymbolGraph(
        code,
        tmp_path,
        lambda: [tmp_path / "builddir"],
        lambda path: stamps.get(path, 0),
    )
    return graph, stamps


def test_callers_are_mapped_with_in_project(tmp_path):
    inside = str(tmp_path / "a.py")
    outside = "/usr/lib/python3/site-packages/x.py"
    build = str(tmp_path / "builddir" / "x.c")
    sub = str(tmp_path / "subprojects" / "y.c")
    calls = [Call(item(n, p), (rng(3),)) for n, p in
             [("a", inside), ("b", outside), ("c", build), ("d", sub)]]
    graph, _ = make(tmp_path, FakeCode(calls))
    answer = graph.related_async(loc(str(tmp_path / "t.py")), "callers").result()
    assert answer.status == "ok"
    assert [r.node.in_project for r in answer.items] == [True, False, False, False]
    assert answer.items[0].sites == (rng(3),)


def test_unavailable_carries_reason(tmp_path):
    graph, _ = make(tmp_path, FakeCode(error=Unavailable("no provider")))
    answer = graph.related_async(loc("t.py"), "callees").result()
    assert (answer.status, answer.reason) == ("unavailable", "no provider")


def test_second_ask_is_cached(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    graph.related_async(loc("t.py"), "callers").result()
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 1


def test_an_empty_answer_is_asked_again(tmp_path):
    """A server still reading the project answers "none": that must not stick."""
    code = FakeCode([])
    graph, _ = make(tmp_path, code)
    graph.related_async(loc("t.py"), "callers").result()
    code.calls = [Call(item("a", "a.py"), ())]
    answer = graph.related_async(loc("t.py"), "callers").result()
    assert [r.node.name for r in answer.items] == ["a"]


def test_a_change_in_any_file_drops_the_answers(tmp_path):
    """The edited file may hold a new call: no answer can say it is unaffected."""
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    graph.related_async(loc("t.py"), "callers").result()
    graph.forget("elsewhere.py")
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 2


def test_changed_stamp_is_a_miss(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, stamps = make(tmp_path, code)
    graph.related_async(loc("t.py"), "callers").result()
    stamps["a.py"] = 1
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 2


def test_forget_drops_answers_from_or_pointing_into_path(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    graph.related_async(loc("t.py"), "callers").result()
    graph.forget("a.py")
    graph.related_async(loc("t.py"), "callers").result()
    graph.forget("t.py")
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 3


def test_recursion_drops_self_item(tmp_path):
    calls = [Call(item("f", "t.py"), ()), Call(item("g", "g.py"), ())]
    graph, _ = make(tmp_path, FakeCode(calls))
    answer = graph.related_async(loc("t.py"), "callers").result()
    assert answer.recursive
    assert [r.node.name for r in answer.items] == ["g"]


def test_mutual_calls_both_appear(tmp_path):
    graph, _ = make(tmp_path, FakeCode([Call(item("g", "g.py"), ())]))
    answer = graph.related_async(loc("f.py"), "callees").result()
    assert not answer.recursive
    assert [r.node.name for r in answer.items] == ["g"]


def test_answer_to_dict_limits_and_totals(tmp_path):
    calls = [Call(item(f"n{i}", "a.py", i), (rng(1),)) for i in range(5)]
    graph, _ = make(tmp_path, FakeCode(calls))
    answer = graph.related_async(loc("t.py"), "callers").result()
    result = answer_to_dict(answer, limit=2, relation="callers")
    assert len(result["items"]) == 2 and result["total"] == 5
    assert result["items"][0]["relation"] == "callers"
    assert result["items"][0]["call_sites"]


def test_item_file_forgotten_in_flight_returns_uncached(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    code.pending = concurrent.futures.Future()
    future = graph.related_async(loc("t.py"), "callers")
    graph.forget("a.py")
    code.pending.set_result(code.calls)
    assert future.result().status == "ok"
    code.pending = None
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 2


def test_centre_changed_once_in_flight_is_asked_again(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    code.pending = concurrent.futures.Future()
    future = graph.related_async(loc("t.py"), "callers")
    graph.forget("t.py")
    first, code.pending = code.pending, None
    first.set_result(code.calls)
    assert future.result().status == "ok"
    assert code.asked == 2


def test_centre_changing_again_is_unavailable(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, _ = make(tmp_path, code)
    futures = [concurrent.futures.Future(), concurrent.futures.Future()]
    code.pending = futures[0]
    result = graph.related_async(loc("t.py"), "callers")
    graph.forget("t.py")
    code.pending = futures[1]
    futures[0].set_result(code.calls)
    graph.forget("t.py")
    futures[1].set_result(code.calls)
    answer = result.result()
    assert answer.status == "unavailable"
    assert "changed" in answer.reason


def test_forget_and_answers_from_two_threads(tmp_path):
    code = FakeCode([Call(item(f"a{i}", f"a{i}.py"), ()) for i in range(20)])
    graph, _ = make(tmp_path, code)
    stop = threading.Event()
    errors = []

    def forgetting():
        try:
            for i in range(1000):
                graph.forget(f"a{i % 20}.py")
        except Exception as error:
            errors.append(error)
        stop.set()

    thread = threading.Thread(target=forgetting)
    thread.start()
    n = 0
    while not stop.is_set() or n < 1000:
        graph.related_async(loc("t.py", n % 50), "callers").result()
        n += 1
    thread.join()
    assert errors == []


def test_stamp_raising_is_unavailable(tmp_path):
    def boom(path):
        raise OSError("gone")

    graph = SymbolGraph(
        FakeCode([Call(item("a", "a.py"), ())]), tmp_path, lambda: [], boom
    )
    answer = graph.related_async(loc("t.py"), "callers").result(timeout=2)
    assert (answer.status, answer.reason) == ("unavailable", "gone")


def test_cancelled_source_future_is_unavailable(tmp_path):
    code = FakeCode()
    graph, _ = make(tmp_path, code)
    code.pending = concurrent.futures.Future()
    future = graph.related_async(loc("t.py"), "callers")
    code.pending.cancel()
    assert future.result(timeout=2).status == "unavailable"


def test_unknown_relation_raises_before_any_request(tmp_path):
    code = FakeCode()
    graph, _ = make(tmp_path, code)
    with pytest.raises(ValueError):
        graph.related_async(loc("t.py"), "cousins")
    assert code.asked == 0


def test_members_are_symbols_with_the_class_as_container(tmp_path):
    symbols = [
        Symbol("A", "class", loc("t.py", 0)),
        Symbol("m", "method", loc("t.py", 1), "A"),
        Symbol("n", "method", loc("t.py", 5), "B"),
    ]
    graph, _ = make(tmp_path, FakeCode(symbols=symbols))
    answer = graph.related_async(loc("t.py", 0), "members").result()
    assert [r.node.name for r in answer.items] == ["m"]


def test_a_nested_type_of_the_same_name_does_not_cut_the_outer_one_short(tmp_path):
    symbols = [
        Symbol("A", "class", loc("t.py", 0), "", Range(Position(0, 0), Position(6, 0))),
        Symbol("A", "class", loc("t.py", 1), "A"),
        Symbol("m", "method", loc("t.py", 4), "A"),
    ]
    graph, _ = make(tmp_path, FakeCode(symbols=symbols))
    answer = graph.related_async(loc("t.py", 0), "members").result()
    assert [r.node.name for r in answer.items] == ["A", "m"]


def test_the_build_folders_are_asked_once_per_answer_not_per_item(tmp_path):
    asked = []
    calls = [Call(item(f"c{i}", f"c{i}.py"), ()) for i in range(5)]
    graph = SymbolGraph(
        FakeCode(calls),
        tmp_path,
        lambda: asked.append(1) or [tmp_path / "builddir"],
        lambda path: 0,
    )
    graph.related_async(loc("t.py"), "callers").result()
    assert len(asked) == 1
