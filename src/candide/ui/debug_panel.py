"""The Debug panel's data: frame labels, and the call stack, the variables and the watches as lazily read PRISM TreeSources."""

from collections.abc import Callable
from dataclasses import dataclass, field

from candide.core.debugger import DebugState, Debugger, Frame, ThreadInfo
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
        self._stop = 0  # which stop's answers are still wanted

    def show(self, state: DebugState, same_stop: bool = False) -> None:
        """The stack of a state; for the stop shown already, what was read of the other threads stays."""
        threads = state.threads or ((ThreadInfo(state.thread or 0, "main"),) if state.frames else ())
        threads = threads if state.status == "paused" else ()
        if same_stop and threads == self._threads:
            return
        if not same_stop:
            self._stop += 1
            self._known, self._reading = {}, set()
        if threads:
            self._known[state.thread or 0] = state.frames
        self._threads = threads
        self._build()
        self.changed()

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
            return row.name if row.stopped else f"{row.name} (running)"
        return row if isinstance(row, str) else frame_label(row)

    def row(self, node: int | None) -> ThreadInfo | Frame | str | None:
        return self._nodes[node].row if node in self._nodes else None

    def thread_ids(self) -> list[int]:
        return [self._nodes[node].row.id for node in self._roots]

    def thread_node(self, thread: int) -> int | None:
        return next((node for node in self._roots if self._nodes[node].row.id == thread), None)

    def top_frame_node(self, thread: int) -> int | None:
        """The first frame of a thread, once read (the one that stopped, by default)."""
        node = self.thread_node(thread)
        children = self._nodes[node].children if node is not None else None
        first = children[0] if children else None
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


@dataclass
class _Node:
    label: str
    ref: int  # 0: nothing to expand
    children: list[int] | None = None  # None: not read yet
    reading: bool = False


@dataclass
class _Rows:
    nodes: list[_Node] = field(default_factory=list)
    roots: list[int] = field(default_factory=list)


class VariablesSource:
    """A frame's scopes, each opened by reading its variables, and each variable with a
    reference by reading its own. Nothing is read until the row is opened.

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

    def _variables_read(self, node: int, variables: list) -> None:
        self._rows.nodes[node].children = [
            self._add(f"{variable.name} = {variable.value}", variable.ref) for variable in variables
        ]

    def _add(self, label: str, ref: int) -> int:
        self._rows.nodes.append(_Node(label, ref))
        return len(self._rows.nodes) - 1


class WatchesSource(VariablesSource):
    """The debugger's watch expressions as the roots, each evaluated in the shown frame and
    opened into the variables of its value, like the variables of a frame."""

    _expressions: list[str] = []  # the watches as the rows were made, whatever the list is now

    def show(self, frame_id: int | None) -> None:
        self._frame += 1
        expressions = list(self._debugger.watches)
        self._expressions = expressions
        self._rows = _Rows()
        self._rows.roots = [self._add(expression, 0) for expression in expressions]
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
        entry.label, entry.ref = f"{expression} = {result.value}", result.ref

    def _failed(self, node: int, expression: str, error: Exception) -> None:
        self._rows.nodes[node].label = f"{expression}: {error}"


class ExceptionFiltersSource:
    """The adapter's exception filters as a PRISM TreeSource: one section, "Break on exceptions",
    whose rows are checkboxes. No filters offered, no section. The rows are the filters as of the
    last `update()` (the tree reads them on the UI thread, a session offers them on its own);
    `changed` tells the tree to read the source again."""

    _SECTION = 0

    def __init__(self, filters: ExceptionFilters, changed: Callable[[], None]):
        self._filters = filters
        self.changed = changed
        self._rows: list[ExceptionFilter] = []

    def update(self) -> None:
        self._rows = self._filters.offered()
        self.changed()

    def root_count(self) -> int:
        return 1 if self._rows else 0

    def root_at(self, index: int) -> int:
        return self._SECTION

    def child_count(self, node: int) -> int:
        return len(self._rows) if node == self._SECTION else 0

    def child_at(self, node: int, index: int) -> int:
        return index + 1

    def has_children(self, node: int) -> bool:
        return node == self._SECTION

    def label(self, node: int) -> str:
        return "Break on exceptions" if node == self._SECTION else self._filter(node).label

    def checked(self, node: int) -> bool | None:
        return None if node == self._SECTION else self._filters.is_on(self._filter(node).id)

    def set_checked(self, node: int, on: bool) -> None:
        filter_id = self._filter(node).id
        if self._filters.is_on(filter_id) != on:
            self._filters.toggle(filter_id)

    def _filter(self, node: int):
        return self._rows[node - 1]


def open_thread(tree, source: CallStackSource, thread: int) -> None:
    node = source.thread_node(thread)
    if node is not None and source.has_children(node):
        tree.expand(node)
