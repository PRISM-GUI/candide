from concurrent.futures import Future

from candide.core.debugger import Frame, Scope, Variable
from candide.ui.debug_panel import VariablesSource, frame_label


def _done(value) -> Future:
    future: Future = Future()
    future.set_result(value)
    return future


class FakeDebugger:
    def __init__(self):
        self.asked = []
        self.pending: dict[int, Future] = {}

    def scopes(self, frame_id):
        self.asked.append(("scopes", frame_id))
        return _done([Scope("Locals", 10), Scope("Globals", 20)])

    def variables(self, ref):
        self.asked.append(("variables", ref))
        return self.pending.get(ref) or _done(
            {
                10: [Variable("x", "1", "int", 0), Variable("point", "Point", "Point", 11)],
                11: [Variable("y", "2", "int", 0)],
            }.get(ref, [])
        )


def _source(debugger=None):
    changes = []
    source = VariablesSource(debugger or FakeDebugger(), lambda call: call(), lambda: changes.append(1))
    return source, changes


def _children(source, node):
    return [source.label(source.child_at(node, index)) for index in range(source.child_count(node))]


def test_a_frame_shows_its_scopes_as_the_roots():
    source, changes = _source()

    source.show(1000)

    assert [source.label(source.root_at(index)) for index in range(source.root_count())] == ["Locals", "Globals"]
    assert len(changes) == 2  # cleared, then the scopes


def test_nothing_is_shown_without_a_frame():
    source, _changes = _source()
    source.show(1000)

    source.show(None)

    assert source.root_count() == 0


def test_a_scope_is_read_when_it_is_first_opened_and_not_again():
    debugger = FakeDebugger()
    source, changes = _source(debugger)
    source.show(1000)
    locals_ = source.root_at(0)

    assert source.child_count(locals_) == 0  # asked for; the answer comes through `changed`
    assert _children(source, locals_) == ["x = 1", "point = Point"]
    assert _children(source, locals_) == ["x = 1", "point = Point"]

    assert debugger.asked.count(("variables", 10)) == 1
    assert len(changes) == 3  # cleared, scopes, variables


def test_only_a_variable_with_a_reference_has_children_and_each_level_is_read_on_opening():
    source, _changes = _source()
    source.show(1000)
    locals_ = source.root_at(0)
    source.child_count(locals_)
    x, point = (source.child_at(locals_, index) for index in range(2))

    assert source.has_children(locals_) is True
    assert source.has_children(x) is False
    assert source.has_children(point) is True
    source.child_count(point)
    assert _children(source, point) == ["y = 2"]


def test_an_answer_that_comes_after_the_frame_changed_is_dropped():
    debugger = FakeDebugger()
    debugger.pending[10] = Future()
    source, changes = _source(debugger)
    source.show(1000)
    source.child_count(source.root_at(0))

    source.show(2000)
    before = len(changes)
    debugger.pending[10].set_result([Variable("late", "0", "int", 0)])

    assert len(changes) == before
    assert _children(source, source.root_at(0)) == []


def test_a_failed_read_leaves_the_scope_empty_instead_of_failing():
    debugger = FakeDebugger()
    failed: Future = Future()
    failed.set_exception(RuntimeError("gone"))
    debugger.pending[10] = failed
    source, _changes = _source(debugger)
    source.show(1000)

    assert source.child_count(source.root_at(0)) == 0
    assert source.child_count(source.root_at(0)) == 0


def test_a_frame_is_shown_as_its_function_and_place():
    assert frame_label(Frame(1, "main", "src/a.py", 1)) == "main  src/a.py:2"
    assert frame_label(Frame(1, "<module>", "", 0)) == "<module>"
