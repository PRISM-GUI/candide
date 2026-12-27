from concurrent.futures import Future

import pytest

prism = pytest.importorskip("prism")

from candide.core.debugger import MOST_LISTED, EvalResult, Frame, Scope, Variable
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
        self.stopping_on: tuple[str, ...] = ()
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


def test_what_is_open_stays_so_at_the_next_stop_whatever_was_read_first():
    debugger = FakeDebugger()
    source, _changes = _source(debugger)

    def numbers(order):
        source.show(1000)
        scopes = [source.root_at(index) for index in range(2)]
        for scope in order(scopes):
            source.child_count(scope)
        point = source.child_at(scopes[0], 1)
        source.child_count(point)
        return scopes, point, source.child_at(point, 0)

    debugger.pending[20] = _done([Variable("x", "1", "int", 0), Variable("x", "2", "int", 0)])
    assert numbers(lambda scopes: scopes) == numbers(reversed)
    hidden = [source.child_at(source.root_at(1), index) for index in range(2)]
    assert [source.label(node) for node in hidden] == ["x = 1", "x = 2"]


def test_a_value_is_said_on_one_line():
    debugger = FakeDebugger()
    debugger.pending[10] = _done([Variable("special variables", "", "", 5), Variable("grid", "[[0 1]\n [2 3]]", "ndarray", 6)])
    source, _changes = _source(debugger)
    source.show(1000)
    source.child_count(source.root_at(0))

    assert _children(source, source.root_at(0)) == ["special variables", "grid = [[0 1] [2 3]]"]


def test_a_row_knows_what_gives_its_value():
    debugger = FakeDebugger()
    debugger.pending[10] = _done([Variable("rows", "[...]", "list", 11), Variable("x", "1", "int", 0, "self.x")])
    debugger.pending[11] = _done([Variable("[0]", "3", "int", 0), Variable("size", "1", "int", 0)])
    source, _changes = _source(debugger)
    source.show(1000)
    scope = source.root_at(0)
    source.child_count(scope)
    rows, x = (source.child_at(scope, index) for index in range(2))
    source.child_count(rows)

    assert [source.expression(node) for node in (None, scope, rows, x)] == ["", "", "rows", "self.x"]
    assert [source.expression(source.child_at(rows, index)) for index in range(2)] == ["rows[0]", "rows.size"]
    assert source.value(x) == "1"


def test_a_row_knows_the_container_it_is_in_and_the_name_the_debugger_gave_it():
    source, _changes = _source()
    source.show(1000)
    scope = source.root_at(0)
    source.child_count(scope)
    x, point = (source.child_at(scope, index) for index in range(2))
    source.child_count(point)
    y = source.child_at(point, 0)

    assert [source.held(node) for node in (None, scope, x, point, y)] == [(0, ""), (0, ""), (10, "x"), (10, "point"), (11, "y")]


def test_a_watch_holds_no_container_but_the_rows_inside_it_do():
    source, _debugger, _changes = _watches("point")
    source.show(1000)
    watch = source.root_at(0)
    source.child_count(watch)

    assert source.held(watch) == (0, "")
    assert source.held(source.child_at(watch, 0)) == (11, "y")


def test_the_line_that_says_which_values_are_listed_is_no_value_to_change():
    debugger = FakeDebugger()
    debugger.pending[10] = _done([Variable(f"v{number}", "1", "int", 0) for number in range(MOST_LISTED)])
    source, _changes = _source(debugger)
    source.show(1000)
    scope = source.root_at(0)
    source.child_count(scope)
    last = source.child_at(scope, MOST_LISTED)

    assert source.label(last).startswith("\u2026 only the first")
    assert (source.expression(last), source.held(last)) == ("", (0, ""))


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
from candide.core.thread_waits import Wait
from candide.ui.debug_panel import CallStackSource, open_thread

MAIN = Frame(1, "main", "a.py", 1, 1)
OUTER = Frame(2, "<module>", "a.py", 98, 1)
WORK = Frame(3, "work", "a.py", 6, 2)


class FakeThreads:
    def __init__(self):
        self.asked = []
        self.answers: dict[int, Future] = {}

    def frames(self, thread):
        self.asked.append(thread)
        return self.answers.get(thread) or _done((WORK,))


def _paused(*threads, frames=(MAIN, OUTER), thread=1, stop=1):
    return DebugState("paused", "", frames, stop, tuple(threads), thread)


def _stack(debugger=None):
    heard, changes = [], []
    source = CallStackSource(debugger or FakeThreads(), lambda call: call(), lambda: changes.append(1))
    source.on_loaded = heard.append
    return source, heard, changes


def _tree(source, node=None):
    """The labels below a node (the roots by default), each followed by its children's."""
    count, at = (source.root_count(), source.root_at) if node is None else (source.child_count(node), lambda i: source.child_at(node, i))
    return [(source.label(at(i)), _tree(source, at(i))) for i in range(count)]


def _worker(source):
    return next(source.root_at(i) for i in range(source.root_count()) if source.row(source.root_at(i)).id == 2)


def test_a_program_with_one_thread_shows_one_thread_with_its_frames_below():
    source, _heard, _changes = _stack()

    source.show(_paused(ThreadInfo(1, "MainThread")))

    assert _tree(source) == [("MainThread", [("main  a.py:2", []), ("<module>  a.py:99", [])])]


def test_what_the_threads_wait_for_is_beside_their_names_until_the_program_goes_on():
    source, _heard, changes = _stack()
    threads = (ThreadInfo(1, "app"), ThreadInfo(2, "app"), ThreadInfo(3, "disk", False))
    source.show(_paused(*threads))
    asked = len(changes)
    said = source.show_waits((Wait(1, "lock", "journal", 2), Wait(2, "lock", "accounts", 1)))
    assert said == "Deadlock: app #1 waits for journal, app #2 waits for accounts: each is had by the next one" and len(changes) == asked + 1
    assert [source.label(source.root_at(i)) for i in range(3)] == [
        "app #1: waits for journal, which app #2 has (deadlock)", "app #2: waits for accounts, which app #1 has (deadlock)", "disk (running)",
    ]  # fmt: skip
    source.show(_paused(*threads, stop=2))
    assert source.label(source.root_at(0)) == "app #1"
    assert source.show_waits((Wait(1, "end"),)) == "" and source.label(source.root_at(0)) == "app #1: waits for a thread to end"


def test_a_state_without_the_threads_list_shows_one_main_thread():
    source, _heard, _changes = _stack()

    source.show(_paused())

    assert [label for label, _children in _tree(source)] == ["main"]


def test_the_frames_of_the_stopped_thread_are_known_and_the_others_are_read_when_opened():
    debugger = FakeThreads()
    source, heard, changes = _stack(debugger)
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    worker = _worker(source)

    assert debugger.asked == []
    assert source.has_children(worker) is True
    assert source.child_count(worker) == 0
    assert debugger.asked == [2]
    assert [source.label(source.child_at(worker, i)) for i in range(source.child_count(worker))] == ["work  a.py:7"]
    source.child_count(worker)

    assert debugger.asked == [2]
    assert heard == [2]
    assert len(changes) == 2


def test_the_rows_are_the_threads_and_the_frames_they_stand_for():
    source, _heard, _changes = _stack()
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    main = source.root_at(0)

    assert source.row(main) == ThreadInfo(1, "MainThread")
    assert source.row(source.child_at(main, 0)) == MAIN
    assert source.row(999) is None
    assert source.top_frame_node(1) == source.child_at(main, 0)
    assert source.top_frame_node(2) is None


def test_once_read_the_frames_of_a_thread_give_its_top_frame():
    source, _heard, _changes = _stack()
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    source.child_count(_worker(source))

    assert source.row(source.top_frame_node(2)) == WORK


def test_a_thread_that_runs_on_has_nothing_to_open_and_is_never_read():
    debugger = FakeThreads()
    source, _heard, _changes = _stack(debugger)
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker", False)))
    worker = _worker(source)

    assert source.label(worker) == "Worker (running)"
    assert source.has_children(worker) is False
    assert source.child_count(worker) == 0
    assert debugger.asked == []


def test_frames_that_could_not_be_read_show_why():
    debugger = FakeThreads()
    failed: Future = Future()
    failed.set_exception(RuntimeError("thread is running"))
    debugger.answers[2] = failed
    source, heard, _changes = _stack(debugger)
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    worker = _worker(source)

    source.child_count(worker)

    assert [label for label, _ in _tree(source)[1][1]] == ["cannot read the stack: thread is running"]
    assert source.top_frame_node(2) is None
    assert heard == [2]


def test_the_same_stop_shown_again_keeps_what_was_read_and_a_new_stop_forgets_it():
    debugger = FakeThreads()
    source, _heard, _changes = _stack(debugger)
    state = _paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker"))
    source.show(state)
    source.child_count(_worker(source))

    source.show(state, same_stop=True)
    assert _tree(source)[1] == ("Worker", [("work  a.py:7", [])])
    assert debugger.asked == [2]

    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker"), stop=2))
    assert source.child_count(_worker(source)) == 0
    assert debugger.asked == [2, 2]


def test_an_answer_that_comes_after_the_stop_changed_is_dropped():
    debugger = FakeThreads()
    debugger.answers[2] = Future()
    source, heard, changes = _stack(debugger)
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    source.child_count(_worker(source))

    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker"), stop=2))
    before = len(changes)
    debugger.answers[2].set_result((WORK,))

    assert len(changes) == before
    assert heard == []


def test_nothing_is_listed_when_the_program_is_not_paused():
    source, _heard, _changes = _stack()
    source.show(_paused(ThreadInfo(1, "MainThread")))

    source.show(DebugState("running", "Running"))

    assert source.root_count() == 0


def test_a_stop_whose_stack_could_not_be_read_lists_its_thread_only():
    source, _heard, _changes = _stack()

    source.show(_paused(ThreadInfo(1, "MainThread"), frames=()))

    assert _tree(source) == [("MainThread", [])]
    assert source.top_frame_node(1) is None


def test_node_ids_do_not_change_when_another_threads_frames_are_read():
    source, _heard, _changes = _stack()
    source.show(_paused(ThreadInfo(2, "Worker"), ThreadInfo(1, "MainThread")))
    main = source.thread_node(1)
    before = (source.thread_node(2), main, source.child_at(main, 0), source.child_at(main, 1))

    source.child_count(source.thread_node(2))

    assert (source.thread_node(2), main, source.child_at(main, 0), source.child_at(main, 1)) == before
    assert source.row(source.child_at(main, 1)) == OUTER


def test_node_ids_do_not_change_when_the_same_stop_is_shown_again_after_running():
    source, _heard, _changes = _stack()
    state = _paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker"))
    source.show(state)
    before = (source.thread_node(2), source.child_at(source.thread_node(1), 1))

    source.show(DebugState("running", "Running"))
    source.show(state, same_stop=True)

    assert (source.thread_node(2), source.child_at(source.thread_node(1), 1)) == before


def test_node_ids_are_all_different():
    source, _heard, _changes = _stack()
    source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
    source.child_count(source.thread_node(2))

    nodes = [source.thread_node(1), source.thread_node(2), *(source.child_at(source.thread_node(t), i) for t in (1, 2) for i in range(source.child_count(source.thread_node(t))))]

    assert len(set(nodes)) == len(nodes) == 5


class _Clicked:
    """A tree of the call stack on a model that is not running, a thread opening as it is picked."""

    def __init__(self):
        self.source = CallStackSource(FakeThreads(), lambda call: call(), lambda: None)
        source = self.source

        class Probe(prism.Model):
            stack = prism.tree_field(source)

            def view(self, vb):
                vb.tree(self.stack, detail=False)

        self.probe = Probe()
        source.changed = self.probe.stack.refresh
        source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker")))
        self.probe.stack.observe_selection(self._open)

    def _open(self, nodes):
        open_thread(self.probe.stack, self.source, self.source.row(nodes[0]).id)

    def click(self, text):
        prism._click(self.probe, text)

    def opened(self, thread):
        return self.probe.stack.is_expanded(self.source.thread_node(thread))


def test_a_click_on_a_closed_thread_leaves_it_open():
    clicked = _Clicked()

    clicked.click("Worker")

    assert clicked.opened(2)


def test_a_click_on_an_open_thread_does_not_close_it():
    clicked = _Clicked()
    clicked.probe.stack.expand(clicked.source.thread_node(1))

    clicked.click("MainThread")

    assert clicked.opened(1)


def test_a_click_on_a_thread_that_runs_on_opens_nothing():
    clicked = _Clicked()
    clicked.source.show(_paused(ThreadInfo(1, "MainThread"), ThreadInfo(2, "Worker", False)))

    clicked.click("Worker (running)")

    assert not clicked.opened(2)


def _exception_source(filters):
    from candide.ui.debug_panel import ExceptionFiltersSource

    source = ExceptionFiltersSource(filters, lambda: None)
    source.update()
    return source


def _offered(*pairs):
    from candide.core.exception_filters import ExceptionFilter, ExceptionFilters

    filters = ExceptionFilters()
    filters.offer([ExceptionFilter(id, label, default) for id, label, default in pairs])
    return filters


def test_no_exception_filters_show_no_section():
    from candide.core.exception_filters import ExceptionFilters

    assert _exception_source(ExceptionFilters()).root_count() == 0


def test_the_exception_filters_are_one_section_of_checkable_rows():
    filters = _offered(("raised", "Raised Exceptions", False), ("uncaught", "Uncaught Exceptions", True))
    source = _exception_source(filters)

    [section] = [source.root_at(each) for each in range(source.root_count())]
    rows = [source.child_at(section, each) for each in range(source.child_count(section))]

    assert source.label(section) == "Break on exceptions"
    assert source.checked(section) is None
    assert [(source.label(each), source.checked(each)) for each in rows] == [
        ("Raised Exceptions", False),
        ("Uncaught Exceptions", True),
    ]


def test_rows_of_filters_that_just_went_do_not_fail_before_the_tree_reads_the_source_again():
    filters = _offered(("raised", "Raised Exceptions", False))
    source = _exception_source(filters)
    row = source.child_at(source.root_at(0), 0)

    filters.offer([])

    assert (source.label(row), source.checked(row)) == ("Raised Exceptions", False)
    source.update()
    assert source.root_count() == 0


def test_ticking_a_row_turns_its_filter_on_and_unticking_turns_it_off():
    filters = _offered(("raised", "Raised Exceptions", False))
    source = _exception_source(filters)
    section = source.root_at(0)
    row = source.child_at(section, 0)

    source.set_checked(row, True)
    assert filters.enabled() == ["raised"]

    source.set_checked(row, False)
    assert filters.enabled() == []


def test_a_watch_that_stops_the_program_has_the_dot_of_a_breakpoint():
    source, debugger, _changes = _watches("x")
    debugger.stopping_on = ("x",)
    source.show(None)
    assert source.label(source.root_at(0)) == "\u25cf x" and source.expression_of(source.root_at(0)) == "x"
