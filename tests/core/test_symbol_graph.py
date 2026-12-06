import concurrent.futures
import pathlib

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


def test_stamp_changing_in_flight_is_not_cached(tmp_path):
    code = FakeCode([Call(item("a", "a.py"), ())])
    graph, stamps = make(tmp_path, code)
    code.pending = concurrent.futures.Future()
    future = graph.related_async(loc("t.py"), "callers")
    stamps["t.py"] = 9
    code.pending.set_result(code.calls)
    assert future.result().status == "unavailable"
    code.pending = None
    graph.related_async(loc("t.py"), "callers").result()
    assert code.asked == 2


def test_members_are_symbols_with_the_class_as_container(tmp_path):
    symbols = [
        Symbol("A", "class", loc("t.py", 0)),
        Symbol("m", "method", loc("t.py", 1), "A"),
        Symbol("n", "method", loc("t.py", 5), "B"),
    ]
    graph, _ = make(tmp_path, FakeCode(symbols=symbols))
    answer = graph.related_async(loc("t.py", 0), "members").result()
    assert [r.node.name for r in answer.items] == ["m"]
