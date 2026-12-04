from concurrent.futures import Future

from candide.core.debugger import EvalResult, Frame, Scope, Variable
from candide.ui.debug_panel import VariablesSource, WatchesSource, frame_label


def _done(value) -> Future:
    future: Future = Future()
    future.set_result(value)
    return future


class FakeDebugger:
    def __init__(self):
        self.asked = []
        self.pending: dict[int, Future] = {}
        self.watches: list[str] = []
        self.evaluated = []
        self.answers: dict[str, Future] = {}

    def evaluate(self, expression, frame_id=None, context="repl"):
        self.evaluated.append((expression, frame_id, context))
        if expression in self.answers:
            return self.answers[expression]
        if expression == "boom":
            failed: Future = Future()
            failed.set_exception(RuntimeError("NameError: boom"))
            return failed
        return _done({"x": EvalResult("1", "int", 0), "point": EvalResult("Point", "Point", 11)}[expression])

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


def _watches(*expressions):
    debugger = FakeDebugger()
    debugger.watches = list(expressions)
    changes = []
    source = WatchesSource(debugger, lambda call: call(), lambda: changes.append(1))
    return source, debugger, changes


def _roots(source):
    return [source.label(source.root_at(index)) for index in range(source.root_count())]


def test_a_watch_without_a_frame_is_listed_by_its_expression_and_not_evaluated():
    source, debugger, _changes = _watches("x", "point")

    source.show(None)

    assert _roots(source) == ["x", "point"]
    assert debugger.evaluated == []


def test_each_watch_is_evaluated_in_the_frame_with_the_watch_context():
    source, debugger, _changes = _watches("x", "point")

    source.show(1000)

    assert _roots(source) == ["x = 1", "point = Point"]
    assert debugger.evaluated == [("x", 1000, "watch"), ("point", 1000, "watch")]


def test_a_watch_that_fails_shows_the_error_instead_of_a_value():
    source, _debugger, _changes = _watches("boom")

    source.show(1000)

    assert _roots(source) == ["boom: NameError: boom"]
    assert source.has_children(source.root_at(0)) is False


def test_a_watch_with_a_reference_opens_into_its_variables():
    source, debugger, _changes = _watches("point")
    source.show(1000)
    node = source.root_at(0)

    assert source.has_children(node) is True
    source.child_count(node)
    assert _children(source, node) == ["y = 2"]
    assert ("variables", 11) in debugger.asked


def test_showing_again_evaluates_again_and_drops_a_late_answer_of_the_earlier_one():
    source, debugger, _changes = _watches("x")
    late: Future = Future()
    debugger.answers["x"] = late
    source.show(1000)

    debugger.answers["x"] = _done(EvalResult("7", "int", 0))
    source.show(1001)
    late.set_result(EvalResult("0", "int", 0))

    assert _roots(source) == ["x = 7"]
    assert debugger.evaluated == [("x", 1000, "watch"), ("x", 1001, "watch")]


def test_a_row_is_its_watch_even_when_the_list_changed_before_the_rows_were_read_again():
    source, debugger, _changes = _watches("x", "point")
    source.show(None)

    debugger.watches.pop(0)

    assert source.expression_of(source.root_at(1)) == "point"
    assert source.expression_of(source.root_at(0)) == "x"


from candide.core.debugger import DebugState, ThreadInfo
from candide.ui.debug_panel import CallStack

MAIN = Frame(1, "main", "a.py", 1, 1)
OUTER = Frame(2, "<module>", "a.py", 98, 1)
WORK = Frame(3, "work", "a.py", 6, 2)


def _paused(*threads, frames=(MAIN, OUTER), thread=1):
    return DebugState("paused", "", frames, 1, tuple(threads), thread)


def test_a_program_with_one_thread_shows_one_open_thread_row_and_its_frames():
    stack = CallStack()

    stack.show(_paused(ThreadInfo(1, "MainThread")))

    assert stack.labels() == ["v MainThread", "    main  a.py:2", "    <module>  a.py:99"]


def test_the_stopped_thread_is_open_and_the_others_are_collapsed():
    stack = CallStack()

    stack.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))

    assert stack.labels() == ["v MainThread", "    main  a.py:2", "    <module>  a.py:99", "> Worker"]


def test_the_rows_are_the_threads_and_the_frames_they_stand_for():
    stack = CallStack()
    stack.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))

    assert [stack.at(index) for index in range(4)] == [ThreadInfo(1, "MainThread"), MAIN, OUTER, ThreadInfo(2, "Worker")]
    assert stack.at(9) is None
    assert stack.top_frame_row() == 1
    assert stack.row_of(ThreadInfo(2, "Worker")) == 3


def test_opening_a_thread_asks_for_its_frames_once_and_then_shows_them():
    stack = CallStack()
    stack.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))

    assert stack.open(2) is True
    assert stack.labels()[-1] == "v Worker"
    stack.loaded(2, (WORK,))

    assert stack.labels()[-2:] == ["v Worker", "    work  a.py:7"]
    assert stack.open(2) is False
    assert stack.top_frame_row(2) == 4


def test_a_thread_that_runs_on_cannot_be_opened():
    stack = CallStack()
    stack.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker", False)))

    assert stack.labels()[-1] == "> Worker (running)"
    assert stack.open(2) is False
    assert stack.labels()[-1] == "> Worker (running)"


def test_frames_that_could_not_be_read_show_why():
    stack = CallStack()
    stack.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    stack.open(2)

    stack.failed(2, "thread is running")

    assert stack.labels()[-2:] == ["v Worker", "    thread is running"]


def test_the_same_stop_shown_again_keeps_the_frames_read_of_another_thread():
    stack = CallStack()
    state = _paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker"))
    stack.show(state)
    stack.open(2)
    stack.loaded(2, (WORK,))

    stack.show(state, same_stop=True)
    assert stack.labels()[-2:] == ["v Worker", "    work  a.py:7"]

    stack.show(state)
    assert stack.labels()[-1] == "> Worker"


def test_nothing_is_listed_when_the_program_is_not_paused():
    stack = CallStack()
    stack.show(_paused(ThreadInfo(1, "MainThread")))

    stack.show(DebugState("running", "Running"))

    assert stack.labels() == []


def test_a_stop_whose_stack_could_not_be_read_lists_its_threads_only():
    stack = CallStack()

    stack.show(_paused(ThreadInfo(1, "MainThread"), frames=()))

    assert stack.labels() == ["v MainThread"]
    assert stack.top_frame_row() is None
