"""The Debug panel's data: frame labels, and the call stack, the variables and the watches as lazily read PRISM TreeSources."""

from collections.abc import Callable
from dataclasses import dataclass, field

import prism

from candide.core.debugger import MOST_LISTED, DebugState, Debugger, Frame, ThreadInfo, Variable
from candide.core.thread_waits import Wait, circle, names_of, said_of, said_of_circle
from candide.core.exception_filters import ExceptionFilter, ExceptionFilters


def frame_label(frame: Frame) -> str:
    return f"{frame.name}  {frame.path}:{frame.line + 1}" if frame.path else frame.name


@dataclass
class _Row:
    row: ThreadInfo | Frame | str  # a str: why a thread's frames are missing
    children: list[int] | None = None  # None: not read yet


class CallStackSource:
    """The call stack as a lazily read PRISM TreeSource: the threads are the roots, the frames of
    a thread its children. The thread that stopped has its frames already; another one is read
    when it is opened (`child_count` runs then), and `on_loaded(thread)` hears the answer.

    `post` runs a call on the UI thread (an answer arrives on another); `changed` tells the
    tree to read the source again."""

    def __init__(
        self,
        debugger: Debugger,
        post: Callable[[Callable[[], None]], None],
        changed: Callable[[], None],
    ):
        self._debugger = debugger
        self._post = post
        self.changed = changed
        self.on_loaded: Callable[[int], None] = lambda thread: None
        self._nodes: dict[int, _Row] = {}
        self._roots: list[int] = []
        self._ids: dict[tuple, int] = {}  # a thread, or a frame of a thread by position: always the same id
        self._known: dict[int, tuple[Frame, ...] | str] = {}  # what was read of each thread
        self._reading: set[int] = set()
        self._threads: tuple[ThreadInfo, ...] = ()
        self._names: dict[int, str] = {}  # of the threads
        self._waits: dict[int, str] = {}  # what a thread waits for, in words, once it is known
        self._stop = 0  # which stop's answers are still wanted
        self._first = (0, 0)  # the thread that stopped, and which of its frames to look at first

    def show(self, state: DebugState, same_stop: bool = False) -> None:
        """The stack of a state; for the stop shown already, what was read of the other threads stays."""
        threads = state.threads or ((ThreadInfo(state.thread or 0, "main"),) if state.frames else ())
        threads = threads if state.status == "paused" else ()
        if same_stop and threads == self._threads:
            return
        if not same_stop:
            self._stop += 1
            self._known, self._reading, self._waits = {}, set(), {}
        self._first = (state.thread or 0, state.first)
        if threads:
            self._known[state.thread or 0] = state.frames
        self._threads, self._names = threads, names_of(threads)
        self._build()
        self.changed()

    def show_waits(self, waits: tuple[Wait, ...]) -> str:
        """What the threads wait for, beside their names; the deadlock in words, "" without one."""
        name_of = lambda thread: self._names.get(thread, "a thread")
        dead = circle(waits)
        self._waits = {wait.thread: said_of(wait, name_of) + (" (deadlock)" if wait.thread in dead else "") for wait in waits}
        self.changed()
        return said_of_circle(dead, waits, name_of)

    def root_count(self) -> int:
        return len(self._roots)

    def root_at(self, index: int) -> int:
        return self._roots[index]

    def child_count(self, node: int) -> int:
        entry = self._nodes[node]
        if entry.children is None:
            self._read(node, entry.row)
            return 0
        return len(entry.children)

    def child_at(self, node: int, index: int) -> int:
        return self._nodes[node].children[index]

    def has_children(self, node: int) -> bool:
        row = self._nodes[node].row
        return isinstance(row, ThreadInfo) and row.stopped

    def label(self, node: int) -> str:
        row = self._nodes[node].row
        if isinstance(row, ThreadInfo):
            name = self._names.get(row.id, row.name)
            waits = self._waits.get(row.id)
            return f"{name} (running)" if not row.stopped else f"{name}: {waits}" if waits else name
        return row if isinstance(row, str) else frame_label(row)

    def row(self, node: int | None) -> ThreadInfo | Frame | str | None:
        return self._nodes[node].row if node in self._nodes else None

    def thread_ids(self) -> list[int]:
        return [self._nodes[node].row.id for node in self._roots]

    def thread_node(self, thread: int) -> int | None:
        return next((node for node in self._roots if self._nodes[node].row.id == thread), None)

    def top_frame_node(self, thread: int) -> int | None:
        """The first frame to look at of a thread, once read."""
        node = self.thread_node(thread)
        children = self._nodes[node].children if node is not None else None
        stopped, first = self._first
        first = children[min(first if thread == stopped else 0, len(children) - 1)] if children else None
        return first if first is not None and isinstance(self._nodes[first].row, Frame) else None

    def _build(self) -> None:
        self._nodes = {}
        self._roots = [self._node(("thread", info.id), _Row(info)) for info in self._threads]
        for node, info in zip(self._roots, self._threads):
            known = self._known.get(info.id)
            self._nodes[node].children = self._frames(info.id, known) if known is not None else ([] if not info.stopped else None)

    def _frames(self, thread: int, frames: tuple[Frame, ...] | str) -> list[int]:
        rows = [frames] if isinstance(frames, str) else frames
        return [self._node(("frame", thread, index), _Row(row, [])) for index, row in enumerate(rows)]

    def _node(self, key: tuple, row: _Row) -> int:
        node = self._ids.setdefault(key, len(self._ids))
        self._nodes[node] = row
        return node

    def _read(self, node: int, thread) -> None:
        if not isinstance(thread, ThreadInfo) or not thread.stopped or thread.id in self._reading:
            return
        self._reading.add(thread.id)
        stop = self._stop
        self._debugger.frames(thread.id).add_done_callback(
            lambda done: self._post(lambda: self._arrived(stop, thread.id, done))
        )

    def _arrived(self, stop: int, thread: int, done) -> None:
        if stop != self._stop:
            return
        error = done.exception()
        self._known[thread] = done.result() if error is None else f"cannot read the stack: {error}"
        self._build()
        self.changed()
        self.on_loaded(thread)


def part_of(whole: str, name: str) -> str:
    """For a debugger that does not say how to reach a part: "[3]" of `rows` is `rows[3]`, "x" of `point` is `point.x`."""
    return whole + name if name.startswith("[") else f"{whole}.{name}" if whole else name


def _row_label(name: str, value: str) -> str:
    """On one line: numpy writes a matrix on several. debugpy's groups of variables have no value."""
    return f"{name} = {' '.join(value.split())}" if value.strip() else name


@dataclass
class _Node:
    label: str
    ref: int  # 0: nothing to expand
    expression: str = ""  # what gives it in the frame; "" for a scope
    value: str = ""
    children: list[int] | None = None  # None: not read yet
    reading: bool = False
    holder: int = 0  # the reference of the row it is in, a scope or a value: where its name is known
    name: str = ""  # the name the debugger gave it there; "" for a scope, and for a row that is no variable


@dataclass
class _Rows:
    nodes: dict[int, _Node] = field(default_factory=dict)
    roots: list[int] = field(default_factory=list)


class VariablesSource:
    """A frame's scopes, each opened by reading its variables, and each variable with a
    reference by reading its own. Nothing is read until the row is opened.

    `post` runs a call on the UI thread (an answer arrives on another); `changed` tells the
    tree to read the source again; `on_scopes(first)` hears of the scopes of a frame."""

    def __init__(
        self,
        debugger: Debugger,
        post: Callable[[Callable[[], None]], None],
        changed: Callable[[], None],
    ):
        self._debugger = debugger
        self._post = post
        self.changed = changed
        self.on_scopes: Callable[[int], None] = lambda _first: None
        self._ids: dict[tuple, int] = {}  # a row by its parent and its name: the same number at each stop, for what is open to stay so
        self._rows = _Rows()
        self._frame = 0  # which frame's answers are still wanted

    def show(self, frame_id: int | None) -> None:
        self._frame += 1
        self._rows = _Rows()
        self.changed()
        if frame_id is not None:
            self._read(self._debugger.scopes(frame_id), self._scopes_read)

    def root_count(self) -> int:
        return len(self._rows.roots)

    def root_at(self, index: int) -> int:
        return self._rows.roots[index]

    def child_count(self, node: int) -> int:
        entry = self._rows.nodes[node]
        if entry.children is None:
            self._open(node, entry)
            return 0
        return len(entry.children)

    def child_at(self, node: int, index: int) -> int:
        return self._rows.nodes[node].children[index]

    def has_children(self, node: int) -> bool:
        return self._rows.nodes[node].ref > 0

    def label(self, node: int) -> str:
        return self._rows.nodes[node].label

    def _open(self, node: int, entry: _Node) -> None:
        if entry.reading or entry.ref <= 0:
            return
        entry.reading = True
        self._read(self._debugger.variables(entry.ref), lambda items: self._variables_read(node, items))

    def _read(self, future, then: Callable[[list], None], failed: Callable[[Exception], None] | None = None) -> None:
        frame = self._frame
        future.add_done_callback(lambda done: self._post(lambda: self._arrived(frame, done, then, failed)))

    def _arrived(self, frame: int, done, then: Callable[[list], None], failed) -> None:
        if frame != self._frame:
            return
        try:
            items = done.result()
        except Exception as error:
            items = []
            if failed is not None:
                failed(error)
                self.changed()
                return
        then(items)
        self.changed()

    def _scopes_read(self, scopes: list) -> None:
        self._rows.roots = [self._add(scope.name, scope.ref) for scope in scopes]
        if scopes:
            self.on_scopes(self._rows.roots[0])

    def _variables_read(self, node: int, variables: list) -> None:
        parent = self._rows.nodes[node]
        self._rows.nodes[node].children = [self._variable_row(parent, node, each) for each in variables]
        if len(variables) >= MOST_LISTED:
            self._rows.nodes[node].children.append(self._add(f"\u2026 only the first {MOST_LISTED:,} are listed: Show as Table has more", 0))

    def _variable_row(self, parent: _Node, node: int, each: Variable) -> int:
        """A row of a container: called as the debugger calls it there, which is where it can be changed."""
        child = self._add(
            _row_label(each.name, each.value), each.ref, each.expression or part_of(parent.expression, each.name), each.value, (node, each.name)
        )
        self._rows.nodes[child].holder, self._rows.nodes[child].name = parent.ref, each.name
        return child

    def expression(self, node: int | None) -> str:
        return self._rows.nodes[node].expression if node is not None else ""

    def held(self, node: int | None) -> tuple[int, str]:
        """The reference of the row this one is in, and the name the debugger gave it there: (0, "") for a scope, or a watch at the top."""
        entry = self._rows.nodes[node] if node is not None else None
        return (entry.holder, entry.name) if entry is not None else (0, "")

    def value(self, node: int | None) -> str:
        return self._rows.nodes[node].value if node is not None else ""

    def _add(self, label: str, ref: int, expression: str = "", value: str = "", place: tuple[int, str] | None = None) -> int:
        """`place`: its parent and its name; none for a root. Two of one name, as a C variable that hides another, are two rows."""
        same = 0
        while (node := self._ids.setdefault((*(place or (None, label)), same), len(self._ids))) in self._rows.nodes:
            same += 1
        self._rows.nodes[node] = _Node(label, ref, expression, value)
        return node


class WatchesSource(VariablesSource):
    """The debugger's watch expressions as the roots, each evaluated in the shown frame and
    opened into the variables of its value, like the variables of a frame."""

    _expressions: list[str] = []  # the watches as the rows were made, whatever the list is now

    def show(self, frame_id: int | None) -> None:
        self._frame += 1
        expressions = list(self._debugger.watches)
        self._expressions = expressions
        self._rows = _Rows()
        self._rows.roots = [self._add(self._said(expression), 0, expression, place=(None, expression)) for expression in expressions]
        self.changed()
        if frame_id is not None:
            for node, expression in zip(self._rows.roots, expressions):
                self._evaluate(node, expression, frame_id)

    def expression_of(self, node: int) -> str | None:
        """The watch a root row is, None for any other row."""
        index = self._rows.roots.index(node) if node in self._rows.roots else None
        return None if index is None else self._expressions[index]

    def _evaluate(self, node: int, expression: str, frame_id: int) -> None:
        self._read(
            self._debugger.evaluate(expression, frame_id, "watch"),
            lambda result: self._evaluated(node, expression, result),
            lambda error: self._failed(node, expression, error),
        )

    def _evaluated(self, node: int, expression: str, result) -> None:
        entry = self._rows.nodes[node]
        entry.label, entry.ref, entry.value = _row_label(self._said(expression), result.value), result.ref, result.value

    def _failed(self, node: int, expression: str, error: Exception) -> None:
        self._rows.nodes[node].label = f"{self._said(expression)}: {error}"

    def _said(self, expression: str) -> str:
        """With a dot, as a breakpoint, when the program stops as it changes."""
        return f"\u25cf {expression}" if expression in self._debugger.stopping_on else expression


class ExceptionFilterLines:
    """The adapter's exception filters, a check box each under "Break on exceptions"; none offered, nothing. Lines,
    not a tree: a tree takes half the Watches' column for the two or three filters an adapter offers. The boxes are
    the filters as of the last `update()`, on the window's thread; a session offers them on its own."""

    def __init__(self, window, filters: ExceptionFilters):
        self.w = window
        self._filters = filters
        self._rows: list[ExceptionFilter] = []
        self._boxes: dict[tuple[str, str], object] = {}  # a box's label is made with it
        self._shown: list = []
        self._places = window.new_field(prism.list_field([]), "debug_exception_places")

    def update(self) -> None:
        self._rows = self._filters.offered()
        self._shown = [self._box(each) for each in self._rows]
        for each, box in zip(self._rows, self._shown):
            box.value = self._filters.is_on(each.id)
        self._places.replace_all([str(at) for at in range(len(self._rows))])
        self.w.has_exception_filters.value = bool(self._rows)

    def shown(self) -> list[tuple[str, bool]]:
        return [(each.label, box.value) for each, box in zip(self._rows, self._shown)]

    def set_on(self, label: str, on: bool) -> None:
        """As a click on its box."""
        self._shown[[each.label for each in self._rows].index(label)].value = on

    def build(self, vb) -> None:
        vb.widget(self.w.debug_exceptions_title)
        vb.each(self._places, lambda part, at: part.widget(self._shown[int(at)]))

    def _box(self, offered: ExceptionFilter):
        key = (offered.id, offered.label)
        if key not in self._boxes:
            box = self.w.new_field(prism.checkbox(False, offered.label), f"debug_exception_{len(self._boxes)}")
            box.observe(lambda on, filter_id=offered.id: self._ticked(filter_id, bool(on)))
            self._boxes[key] = box
        return self._boxes[key]

    def _ticked(self, filter_id: str, on: bool) -> None:
        if self._filters.is_on(filter_id) != on:
            self._filters.toggle(filter_id)


def open_thread(tree, source: CallStackSource, thread: int) -> None:
    node = source.thread_node(thread)
    if node is not None and source.has_children(node):
        tree.expand(node)
