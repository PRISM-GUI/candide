"""The Debug panel's data: frame labels, and the variables as a lazily read PRISM TreeSource."""

from collections.abc import Callable
from dataclasses import dataclass, field

from candide.core.debugger import DebugState, Debugger, Frame, ThreadInfo


def frame_label(frame: Frame) -> str:
    return f"{frame.name}  {frame.path}:{frame.line + 1}" if frame.path else frame.name


@dataclass
class _Entry:
    info: ThreadInfo
    frames: tuple[Frame, ...] | str | None  # None: not read yet; a str: why it could not be
    open: bool


class CallStack:
    """The call stack as the rows of a list: each thread, then its frames when it is open. The
    thread that stopped is open; another one opens when picked and its frames are read then.

    A row is a ThreadInfo, a Frame, or the text saying why a thread's frames are missing."""

    def __init__(self) -> None:
        self._entries: list[_Entry] = []
        self._stopped: int | None = None

    def show(self, state: DebugState, same_stop: bool = False) -> None:
        """The stack of a state; for the stop shown already, what was read of the other threads stays."""
        kept = {each.info.id: each for each in self._entries} if same_stop else {}
        threads = state.threads or ((ThreadInfo(state.thread or 0, "main"),) if state.frames else ())
        self._stopped = state.thread
        self._entries = (
            [self._entry(info, state, kept.get(info.id)) for info in threads] if state.status == "paused" else []
        )

    def labels(self) -> list[str]:
        return [label for _row, label in self._listed()]

    def at(self, index: int | None) -> ThreadInfo | Frame | str | None:
        listed = self._listed()
        return listed[index][0] if index is not None and 0 <= index < len(listed) else None

    def row_of(self, row: ThreadInfo | Frame) -> int | None:
        rows = [each for each, _label in self._listed()]
        return rows.index(row) if row in rows else None

    def top_frame_row(self, thread: int | None = None) -> int | None:
        """The row of the first frame of a thread (the one that stopped by default)."""
        entry = self._entry_of(self._stopped if thread is None else thread)
        frames = entry.frames if entry is not None and isinstance(entry.frames, tuple) else ()
        return self.row_of(frames[0]) if frames else None

    def open(self, thread: int) -> bool:
        """Opens a thread; True when its frames have still to be read."""
        entry = self._entry_of(thread)
        if entry is None or not entry.info.stopped:
            return False
        entry.open = True
        return entry.frames is None

    def loaded(self, thread: int, frames: tuple[Frame, ...]) -> None:
        self._set(thread, frames)

    def failed(self, thread: int, message: str) -> None:
        self._set(thread, message)

    def _entry(self, info: ThreadInfo, state: DebugState, kept: _Entry | None) -> _Entry:
        if info.id == state.thread:
            return _Entry(info, state.frames, True)
        return _Entry(info, kept.frames, kept.open) if kept is not None else _Entry(info, None, False)

    def _set(self, thread: int, frames: tuple[Frame, ...] | str) -> None:
        entry = self._entry_of(thread)
        if entry is not None:
            entry.frames = frames

    def _entry_of(self, thread: int | None) -> _Entry | None:
        return next((each for each in self._entries if each.info.id == thread), None)

    def _listed(self) -> list[tuple[ThreadInfo | Frame | str, str]]:
        return [pair for each in self._entries for pair in _listed(each)]


def _listed(entry: _Entry) -> list[tuple[ThreadInfo | Frame | str, str]]:
    name = entry.info.name
    head = f"> {name} (running)" if not entry.info.stopped else f"{'v' if entry.open else '>'} {name}"
    if not entry.open:
        return [(entry.info, head)]
    below = [entry.frames] if isinstance(entry.frames, str) else entry.frames or ()
    return [(entry.info, head), *((row, "    " + (row if isinstance(row, str) else frame_label(row))) for row in below)]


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
