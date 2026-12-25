"""The diagram.* commands: show a Mermaid diagram an agent drew, check it against the code, and
report what the user selected. Candide's MCP server lists every command, so agents get them as tools."""

from __future__ import annotations

import contextlib
import dataclasses
import difflib
import logging
import pathlib
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from candide.core.chart_pictures import count_of
from candide.core.code_model import HierarchyItem, Symbol, Unavailable
from candide.core.core import Core
from candide.core.diagram_check import FAILURES, ArrowCheck, Lsp, Resolution, check, resolve
from candide.core.location import Location
from candide.core.mermaid import CARD_LINES, Block, Box, Parsed, card_lines, mermaid_blocks, parse
from candide.core.picture import Picture
from candide.plugins.symbol_graph import WAIT_SECONDS

ArrowKey = tuple[str, str, int]
_LIKE = 0.6  # how much of a changed block must be left to be the same one
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Shown:
    parsed: Parsed
    source: str
    path: str | None  # where it came from (show_file), else None
    index: int  # the Markdown block, 0 otherwise; -1 once it is no longer there
    first_line: int  # the file line of the source's first line
    generation: int  # which source: a recheck keeps it
    run: int = 0  # which checking job: a recheck takes a new one
    diagram: str = ""  # the key of the diagram it is shown as
    blocks: tuple[str, ...] = ()  # the texts of all those of the file, to find this one again in a newer version


def followed(before: Sequence[str], now: Sequence[str], index: int) -> int | None:
    """Where the block that was at `index` is now: among those that did not change, or in the place of one that did."""
    for what, start, end, first, last in difflib.SequenceMatcher(None, before, now, autojunk=False).get_opcodes():
        if start <= index < end and what == "equal" or start <= index < end and end - start == last - first:
            return first + index - start
        if start <= index < end:
            best = max(range(first, last), key=lambda at: _likeness(before[index], now[at]), default=None)
            if best is None or max(_likeness(before[index], now[best])) < _LIKE:
                return None
            nearest = max(range(start, end), key=lambda at: _likeness(before[at], now[best]))
            return best if nearest == index else None
    return None


def _likeness(one: str, other: str) -> tuple[float, float]:
    """By their lines after the first, which says only what a diagram is; then by their letters."""
    lines = (text.splitlines()[1:] for text in (one, other))
    return difflib.SequenceMatcher(None, *lines).ratio(), difflib.SequenceMatcher(None, one, other).ratio()


def workspace_key(root: pathlib.Path, path: str) -> str:
    """`path` as the code model names files: relative to the project in POSIX form, else absolute."""
    resolved = (root / path).resolve()
    return resolved.relative_to(root).as_posix() if resolved.is_relative_to(root) else resolved.as_posix()


def is_inside(root: pathlib.Path, path: str) -> bool:
    return (root / path).resolve().is_relative_to(root)


def _anchor_with_key(root: pathlib.Path, anchor: str) -> str:
    path, hash_, name = anchor.partition("#")
    return f"{workspace_key(root, path)}{hash_}{name}" if path else anchor


def _normalised(root: pathlib.Path, box: Box) -> Box:
    if box.anchor is None or not box.anchor.strip():
        return box
    return dataclasses.replace(box, anchor=_anchor_with_key(root, box.anchor))


class CoreLsp:
    """The `Lsp` the checker asks, answered by the code model; opens a document before asking its server."""

    def __init__(self, core: Core):
        self._core = core
        self._root = core.workspace.root.resolve()
        self._local = threading.local()

    def _key(self, path: str) -> str:
        return workspace_key(self._root, path)

    def _provider(self, path: str):
        language = self._core.languages.for_path(path)
        return self._core.code_model.provider_of(language.name) if language else None

    def _opened(self, path: str):
        graph = self._core.symbol_graph
        if graph is None:
            raise Unavailable("the symbol graph plugin is not loaded")
        return graph.opened(path, WAIT_SECONDS)

    def _ask(self, path: str, future_of) -> list:
        with self._opened(path):
            return future_of().result(WAIT_SECONDS)

    def has_server(self, path: str) -> bool:
        return self._provider(self._key(path)) is not None

    def indexing(self, path: str) -> bool:
        providers = [self._provider(self._key(path))] if path else self._core.code_model.providers()
        return any(bool(getattr(p, "indexing", False)) for p in providers) or self._scanning_imports()

    def _scanning_imports(self) -> bool:
        """The first scan of the module map is imports still being read, which an answer must not hide."""
        return bool(getattr(self._core.module_map, "partial", False))

    def exists(self, path: str) -> bool:
        return (self._root / self._key(path)).exists()

    def symbols(self, path: str) -> list[Symbol]:
        key = self._key(path)
        return self._ask(key, lambda: self._core.code_model.document_symbols_async(key))

    @contextlib.contextmanager
    def held(self):
        """For the `with` block, name lookups keep a file of each language open (opened at the first
        lookup, closed at the end): clangd would re-parse them on every open."""
        stack = contextlib.ExitStack()
        self._local.held = [stack, None]
        try:
            with stack:
                yield
        finally:
            self._local.held = None

    def workspace_symbols(self, name: str) -> list[Symbol]:
        with self._files_open():
            return self._core.code_model.workspace_symbols_async(name).result(WAIT_SECONDS)

    @contextlib.contextmanager
    def _files_open(self):
        held = getattr(self._local, "held", None)
        if held is None:
            with contextlib.ExitStack() as stack:
                self._open_a_file_per_server(stack)
                yield
        else:
            self._open_once(held)
            yield

    def _open_once(self, held: list) -> None:
        """Opens at the first lookup; a failure is remembered so every later lookup of the run fails too."""
        if held[1] is None:
            try:
                self._open_a_file_per_server(held[0])
                held[1] = True
            except Unavailable as error:
                held[1] = error
        if held[1] is not True:
            raise held[1]

    def _open_a_file_per_server(self, stack: contextlib.ExitStack) -> None:
        files = self._first_file_of_each_server()
        opened = [path for path in files if self._try_open(stack, path)]
        if files and not opened and not self._any_server_ready():
            raise Unavailable("no language server could start")
        if not files and not self._any_server_ready():
            raise Unavailable("no language server runs and the project has no file for one")

    def _try_open(self, stack: contextlib.ExitStack, path: str) -> bool:
        try:
            stack.enter_context(self._opened(path))
            self._core.code_model.document_symbols_async(self._key(path)).result(WAIT_SECONDS)
            return True
        except FAILURES:
            return False

    def _any_server_ready(self) -> bool:
        ready = (getattr(p, "wait_ready", None) for p in self._core.code_model.providers())
        return any(wait(0) for wait in ready if wait is not None)

    def _first_file_of_each_server(self) -> list[str]:
        """Workspace symbols come from running servers, and a server runs and knows a file only while a
        document of it is open: the answer to a lookup with nothing open would be an empty one."""
        first: dict[str, str] = {}
        for path in self._core.workspace.files():
            language = self._core.languages.code_for_path(path)
            if language and self._core.code_model.provider_of(language.name) is not None:
                first.setdefault(language.name, path)
        return list(first.values())

    def references(self, at: Location) -> list[Location]:
        return self._ask(at.path, lambda: self._core.code_model.references_async(at))

    def supertypes(self, at: Location) -> list[HierarchyItem]:
        return self._ask(at.path, lambda: self._core.code_model.supertypes_async(at))

    def definition(self, at: Location) -> list[Location]:
        return self._ask(at.path, lambda: self._core.code_model.definition_async(at))

    def imports(self, path: str) -> set[str]:
        module_map = self._core.module_map
        if module_map is None:
            raise Unavailable("the module map is not loaded")
        key = self._key(path)
        return {target for source, target in module_map.uses() if source == key}

    def text(self, path: str) -> str:
        try:
            return _text_of(self._core, self._root, self._key(path))
        except LookupError as error:
            raise Unavailable(str(error)) from error


def _text_of(core: Core, root: pathlib.Path, key: str) -> str:
    """The file's text, an open editor's over the disk's; LookupError when it cannot be read."""
    document = core.documents.get(key)
    if document is not None:
        return document.text
    try:
        return (root / key).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise LookupError(f"cannot read {key}: {error}") from error


def _anchor_path(box: Box) -> str:
    return (box.anchor or "").partition("#")[0]

def _errors(parsed: Parsed) -> list[dict]:
    return [{"line": e.line, "message": e.message} for e in parsed.errors]


def _report(status: str, errors: list[dict], boxes: int = 0, arrows: int = 0) -> dict:
    return {"status": status, "errors": errors, "boxes": boxes, "arrows": arrows}


def _failure(message: str) -> dict:
    return _report("error", [{"line": 0, "message": message}])


def _where(location: Location) -> str:
    return f"{location.path}:{location.range.start.line + 1}"


@dataclass
class _State:
    """What one diagram on show holds: the source, its check results, its run counter, retries and selection."""

    shown: Shown | None = None
    boxes: dict[str, Resolution] = dataclasses.field(default_factory=dict)
    arrows: dict[ArrowKey, ArrowCheck] = dataclasses.field(default_factory=dict)
    selection: tuple[str, object] = ("none", None)
    finished: int = 0
    retries: tuple[int, int] = (0, 0)  # (generation, attempts so far)
    trouble: str = ""  # why a newer source is not the one on show


AGENT_DIAGRAM = "diagram"


def agent_key(name: str = "") -> str:
    return f"agent:{name or AGENT_DIAGRAM}"


def diagram_key(root: pathlib.Path, path: str, index: int = 0) -> str:
    """The key of a file's diagram: the file, plus `#n` (1-based) for a Markdown file's n-th block. One on show keeps
    its key when its block moves: see `DiagramsPlugin.key_of`."""
    key = workspace_key(root, path)
    return key if key.lower().endswith(".mmd") else f"{key}#{index + 1}"


class DiagramsPlugin:
    def __init__(self, core: Core, lsp: Lsp | None = None):
        self._core = core
        self._root = core.workspace.root.resolve()
        self._lsp: Lsp = lsp or CoreLsp(core)
        self._executor = ThreadPoolExecutor(2, thread_name_prefix="candide-diagrams")
        self._cond = threading.Condition()
        self._generations = 0
        self._runs = 0
        self._stopped = False
        self._diagrams: dict[str, _State] = {}
        self._recent: list[str] = []  # keys, the one used last at the end
        # simplify: any edit clears every cached answer, as SymbolGraph.forget does; upgrade with per-file dependencies.
        self._epoch = 0
        self._box_cache: dict[tuple[str, bool], Resolution] = {}
        self._arrow_cache: dict[tuple, ArrowCheck] = {}
        self._observers: list[Callable[[str], None]] = []
        self._shown_observers: list[Callable[[str], None]] = []
        # simplify: a run that ends partial is retried a few times on a timer; upgrade: the servers' progress events.
        self.retry_seconds = 3.0
        self.max_retries = 5
        self._timers: list[threading.Timer] = []
        self._module_map_unsubscribe: Callable[[], None] | None = None
        self._unsubscribers = [
            core.workspace.observe(self._files_changed),
            core.documents.observe(self._document_event),
        ]
        commands = core.commands
        commands.command("diagram.show")(self.show)
        commands.command("diagram.show_file")(self.show_file)
        commands.command("diagram.check")(self.check)
        commands.command("diagram.picture")(self.picture)
        commands.command("diagram.selection")(self.selection)

    def stop(self) -> None:
        with self._cond:
            self._stopped = True
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        if self._module_map_unsubscribe is not None:
            self._module_map_unsubscribe()
        for timer in self._timers:
            timer.cancel()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def show(self, source: str, name: str = "") -> dict:
        """Shows a Mermaid diagram in a Candide editor tab and starts checking it against the code:
        a box's `click ID "path#symbol"` (workspace-relative path) must name an existing symbol, and an
        arrow must be a real use. `name` titles the tab: showing again under the same name redraws that
        tab (iterate on one diagram), another name opens another tab. Mermaid's `flowchart`/`graph`, `classDiagram`,
        `sequenceDiagram`, `stateDiagram-v2`, `erDiagram`, `mindmap`, `timeline` and the charts `pie` (drawn as bars, the largest
        first), `xychart`, `gantt`, `journey`, `quadrantChart`, `gitGraph`, `kanban`, `packet`, `sankey`,
        `block`, `architecture-beta` (services on the side their wires say: `web:R --> L:db`), `radar-beta`, `treemap-beta`,
        `requirementDiagram` and `C4Context`/`C4Container`/`C4Component`/`C4Dynamic`/`C4Deployment` (laid out on their own; `click` works in
        them) are read, not Mermaid's others (`zenuml`...); a table of what it shows stands under a chart;
        colours and styles are ignored, and a node keeps its shape when it is a decision `{}`, a store `[()]` or a start
        or an end `([])`; any other is a card. In a label, `<br/>` goes between a
        short title and the lines under it; put a decision's Yes and No on its arrows. To shape the drawing:
        `direction LR` in a subgraph lays that one out its own way (a row of steps in a `TD` diagram), a longer
        arrow (`--->`, `---->`) reaches one or two ranks further, and `A ~~~ B` keeps B after A with no arrow. `-.->` is not
        checked, nor are sequences, states, entities, requirements, C4 relations, mindmaps and timelines. A box without a click whose label
        is a symbol's exact name is anchored to it; other labels are prose, not checked. Keep a label within
        4 lines of 44 characters. Draw a real call as `-->` even when it is reported unknown. Returns at once, without waiting:
        {status "ok" or "error", errors [{line, message}] (lines are 1-based), boxes, arrows, and values of a chart (its numbers,
        tasks, commits...)}.
        On an error nothing is shown. Read the checks with diagram.check, and look at the drawing with
        diagram.picture."""
        return self._show(Block(1, source), agent_key(name), None, 0, (source,))

    def show_file(self, path: str, index: int = 0) -> dict:
        """Shows the Mermaid diagram of a `.mmd` file, or the `index`-th (from 0) mermaid block of a
        Markdown file, the way diagram.show does (one tab per file or block), and re-shows it when the
        file changes. An open, unsaved editor's text wins over the disk. Returns at once:
        {status "ok" or "error", errors [{line, message}] (1-based lines of the file), boxes, arrows}."""
        if not is_inside(self._root, path):
            return _failure("outside the workspace")
        key = workspace_key(self._root, path)
        try:
            blocks = self._blocks(key)
            if not 0 <= index < len(blocks):
                raise LookupError(f"no mermaid block {index}")
        except LookupError as error:
            return _failure(str(error))
        return self._show(blocks[index], self.key_of(path, index), key, index, _texts(blocks))

    def key_of(self, path: str, index: int) -> str:
        """The key of a file's `index`-th block: the one it is on show under, or a free one."""
        with self._cond:
            shown = {(state.shown.path, state.shown.index): key for key, state in self._diagrams.items()}
            wanted = diagram_key(self._root, path, index)
            if (held := shown.get((workspace_key(self._root, path), index))) is not None or wanted not in self._diagrams:
                return held or wanted
            return next(key for n in range(2, len(shown) + 3) if (key := f"{wanted}.{n}") not in self._diagrams)

    def picture(self, name: str = "", max_side: int = 1600) -> Picture | str:
        """A picture of the diagram as the user sees it, to look at and improve: crossing arrows, long
        labels, a drawing too tall or too wide. `name` is the one given to diagram.show; without it,
        the focused diagram. `max_side` (200 to 4000): the longest side in pixels; ask for more when the
        text of a big diagram is too small to read."""
        from candide.ui.diagram_tab import diagram_picture  # the drawing is the tab's

        key = agent_key(name) if name else self._focus
        png = diagram_picture(self, key, min(max(max_side, 200), 4000)) if key else None
        if png is None:
            return f"No diagram named {name!r}" if name else "No diagram is shown"
        return Picture(png)

    def check(self, wait_seconds: float = 0) -> dict:
        """The checks of the focused diagram (the tab made current last, or the one shown last), after
        waiting up to `wait_seconds` for them to finish
        (0 reports what is known now). Lines are the 1-based Mermaid lines. Returns
        {status "ok" or "none" (no diagram), partial (checks still running or a language server still
        indexing: check again), broken [{id, line, anchor, reason}] (the anchor names nothing, or lies
        outside the workspace), ambiguous [{id, line, anchor, others ["path:line"]}] (several symbols
        match), unconfirmed [{from, to, n, line, kind}] (the code has no such use, nor the target's
        name in the source; n numbers parallel arrows), unknown [{id, line, reason} or {from, to, n, line,
        reason}] (could not be checked: a call through a template, say; nothing to change),
        long_labels [{id, line, lines}] (cards too tall to read: shorten them),
        unanchored [{id, line}] (boxes with no code anchor: not checked), unchecked [{from, to, n, line,
        reason}] (arrows not checked: a box is broken, unanchored or unknown, a dotted arrow, or a symbol
        to a file)}. A box or arrow in no list was confirmed. Lines are lines of the file the diagram came
        from (of the call's source for diagram.show). When the code is saved or changes on disk the checks
        of the diagrams on show run again: check again, results never describe code older than the last save."""
        return self.checks(self._focus, wait_seconds)

    def checks(self, diagram: str | None, wait_seconds: float = 0) -> dict:
        """`check` for the diagram under the key `diagram`."""
        with self._cond:
            self._cond.wait_for(lambda: self._settled(diagram), wait_seconds)
            return self._report_checks(self._diagrams.get(diagram))

    def selection(self) -> dict:
        """What the user selected in the focused diagram. {kind: "none"}, or for a box {kind "box", id, label,
        anchor, path, line (1-based line of the symbol in the code, None for a file or unresolved),
        mermaid_line, check ("ok", "ambiguous", "broken", "unanchored", "unknown" or "pending")}, or for an
        arrow {kind "arrow", from, to, n, label, mermaid_line, check ("confirmed", "unconfirmed", "unknown",
        "unchecked" or "pending")}."""
        with self._cond:
            state = self._diagrams.get(self._focus)
            if state is None:
                return {"kind": "none"}
            kind, key = state.selection
            if kind == "box":
                box = next((b for b in state.shown.parsed.boxes if b.id == key), None)
                return self._box_selection(state, box) if box else {"kind": "none"}
            if kind == "arrow":
                arrow = next((a for a in state.shown.parsed.arrows if (a.source, a.target, a.n) == key), None)
                return self._arrow_selection(state, arrow) if arrow else {"kind": "none"}
            return {"kind": "none"}

    def _settled(self, diagram: str | None) -> bool:
        state = self._diagrams.get(diagram)
        return state is None or state.finished >= state.shown.run

    @property
    def _focus(self) -> str | None:
        return self._recent[-1] if self._recent else None

    def _use(self, diagram: str) -> None:
        """Under the lock: `diagram` is the one used last, so the one `check` and `selection` answer for."""
        self._recent = [*(k for k in self._recent if k != diagram), diagram]

    def focus(self, diagram: str) -> None:
        with self._cond:
            if diagram in self._diagrams:
                self._use(diagram)

    def known(self) -> list[str]:
        """The keys of the diagrams shown and not forgotten."""
        with self._cond:
            return list(self._diagrams)

    def forget(self, diagram: str) -> None:
        """Drops the diagram: runs still going for it change nothing."""
        with self._cond:
            self._diagrams.pop(diagram, None)
            self._recent = [k for k in self._recent if k != diagram]

    def select(self, kind: str, key: str | ArrowKey | None, diagram: str | None = None) -> None:
        diagram = self._focus if diagram is None else diagram
        with self._cond:
            state = self._diagrams.get(diagram)
            if state is None:
                return
            state.selection = (kind, tuple(key) if kind == "arrow" else key)
            self._use(diagram)
        self._notify(diagram)

    def current(self, diagram: str | None = None) -> Shown | None:
        with self._cond:
            state = self._diagrams.get(self._focus if diagram is None else diagram)
            return state.shown if state else None

    def boxes(self, diagram: str | None = None) -> dict[str, Resolution]:
        with self._cond:
            state = self._diagrams.get(self._focus if diagram is None else diagram)
            return dict(state.boxes) if state else {}

    def arrows(self, diagram: str | None = None) -> dict[ArrowKey, ArrowCheck]:
        with self._cond:
            state = self._diagrams.get(self._focus if diagram is None else diagram)
            return dict(state.arrows) if state else {}

    def observe(self, callback: Callable[[str], None]) -> Callable[[], None]:
        """`callback(key)` is called when the diagram under `key` was shown again or got a result."""
        self._observers.append(callback)

        def unsubscribe() -> None:
            if callback in self._observers:
                self._observers.remove(callback)

        return unsubscribe

    def observe_shown(self, callback: Callable[[str], None]) -> Callable[[], None]:
        """`callback(key)` is called when a diagram was shown (by a command, not re-shown after a file change)."""
        self._shown_observers.append(callback)
        return lambda: self._shown_observers.remove(callback) if callback in self._shown_observers else None

    def _notify_shown(self, diagram: str) -> None:
        for callback in list(self._shown_observers):
            try:
                callback(diagram)
            except Exception:
                _log.exception("a diagram observer failed")

    def _notify(self, diagram: str) -> None:
        for callback in list(self._observers):
            try:
                callback(diagram)
            except Exception:
                _log.exception("a diagram observer failed")

    def trouble(self, diagram: str) -> str:
        """Why the diagram on show is not the newest: its file has a mistake now, or lost it."""
        with self._cond:
            state = self._diagrams.get(diagram)
            return state.trouble if state else ""

    def _blocks(self, key: str) -> list[Block]:
        text = self._text_of(key)
        return [Block(1, text)] if key.lower().endswith(".mmd") else mermaid_blocks(text)

    def _text_of(self, key: str) -> str:
        return _text_of(self._core, self._root, key)

    def _show(self, block: Block, diagram: str, path: str | None, index: int, blocks: tuple[str, ...], reshow: bool = False) -> dict:
        parsed = parse(block.text, block.first_line)
        if parsed.errors:
            return _report("error", _errors(parsed))
        if not self._install(Shown(parsed, block.text, path, index, block.first_line, 0, diagram=diagram, blocks=blocks), reshow):
            return _failure("the diagrams plugin is stopped")
        report = _report("ok", [], len(parsed.boxes), len(parsed.arrows))
        return {**report, "values": count_of(parsed.chart)} if parsed.chart else report

    def _install(self, shown: Shown, reshow: bool) -> bool:
        diagram = shown.diagram
        with self._cond:
            if self._stopped:
                return False
            if reshow and diagram not in self._diagrams:
                return True  # forgotten while its file was read: a re-show must not bring it back
            self._generations += 1
            state = self._diagrams.setdefault(diagram, _State())
            state.trouble = ""
            state.selection = _kept_selection(state.selection, shown.parsed)
            self._start(state, dataclasses.replace(shown, generation=self._generations))
            if not reshow:
                self._use(diagram)
        self._notify(diagram)
        if not reshow:
            self._notify_shown(diagram)
        return True

    def _start(self, state: _State, shown: Shown) -> None:
        """Under the lock: makes `shown` the source of `state` and checks it on a new run."""
        self._runs += 1
        shown = dataclasses.replace(shown, run=self._runs)
        state.shown, state.boxes, state.arrows = shown, {}, {}
        self._watch_module_map()
        self._executor.submit(self._run, shown)

    def _watch_module_map(self) -> None:
        module_map = self._core.module_map
        if not self._stopped and self._module_map_unsubscribe is None and hasattr(module_map, "observe"):
            self._module_map_unsubscribe = module_map.observe(self._module_map_changed)

    def _module_map_changed(self) -> None:
        if getattr(self._core.module_map, "partial", False):
            return
        for diagram in self._keys():
            if self.checks(diagram)["partial"]:
                self._recheck(diagram)

    def _keys(self) -> list[str]:
        with self._cond:
            return list(self._diagrams)

    def _recheck(self, diagram: str) -> None:
        with self._cond:
            state = self._diagrams.get(diagram)
            if state is None or self._stopped:
                return
            self._start(state, state.shown)
        self._notify(diagram)

    def _is_current(self, shown: Shown) -> bool:
        state = self._diagrams.get(shown.diagram)
        return state is not None and state.shown.run == shown.run

    def _run(self, shown: Shown) -> None:
        self._notify(shown.diagram)
        try:
            with getattr(self._lsp, "held", contextlib.nullcontext)():
                resolved = self._resolve_boxes(shown)
                self._check_arrows(shown, resolved)
        except Exception as error:
            _log.exception("checking a diagram failed")
            self._record_failure(shown, error)
        finally:
            self._finish(shown)
        self._retry_if_partial(shown)

    def _retry_if_partial(self, shown: Shown) -> None:
        with self._cond:
            if not self._is_current(shown) or self._stopped:
                return
            state = self._diagrams[shown.diagram]
            generation, attempts = state.retries
            attempts = attempts if generation == shown.generation else 0
            if attempts >= self.max_retries or not self._report_checks(state)["partial"]:
                return
            state.retries = (shown.generation, attempts + 1)
            timer = threading.Timer(self.retry_seconds, self._retry, (shown,))
            timer.daemon = True
            self._timers = [t for t in self._timers if t.is_alive()] + [timer]
            timer.start()

    def _retry(self, shown: Shown) -> None:
        with self._cond:
            if not self._is_current(shown):
                return
        self._recheck(shown.diagram)

    def _record_failure(self, shown: Shown, error: Exception) -> None:
        reason = f"checking failed: {error or type(error).__name__}"
        with self._cond:
            if not self._is_current(shown):
                return
            state = self._diagrams[shown.diagram]
            for box in shown.parsed.boxes:
                state.boxes.setdefault(box.id, Resolution("unknown", reason=reason))
            for a in shown.parsed.arrows:
                state.arrows.setdefault((a.source, a.target, a.n), ArrowCheck("unknown", reason))

    def _finish(self, shown: Shown) -> None:
        with self._cond:
            state = self._diagrams.get(shown.diagram)
            if state is not None:
                state.finished = max(state.finished, shown.run)
            self._cond.notify_all()
        self._notify(shown.diagram)

    def _resolve_boxes(self, shown: Shown) -> dict[str, Resolution]:
        resolved: dict[str, Resolution] = {}
        for box in shown.parsed.boxes:
            if not self._is_current(shown):
                break
            resolved[box.id] = self._resolution(box)
            if not self._store(shown, "boxes", box.id, resolved[box.id]):
                break
        return resolved

    def _check_arrows(self, shown: Shown, resolved: dict[str, Resolution]) -> None:
        if len(resolved) < len(shown.parsed.boxes):
            return
        for arrow in shown.parsed.arrows:
            if not self._is_current(shown):
                return
            result = self._arrow_check(arrow, resolved[arrow.source], resolved[arrow.target])
            if not self._store(shown, "arrows", (arrow.source, arrow.target, arrow.n), result):
                return

    def _store(self, shown: Shown, field: str, key, value) -> bool:
        with self._cond:
            if not self._is_current(shown):
                return False
            getattr(self._diagrams[shown.diagram], field)[key] = value
        self._notify(shown.diagram)
        return True

    def _cached(self, cache: dict, key, compute):
        with self._cond:
            epoch = self._epoch
            if key in cache:
                return cache[key]
        answer = compute()
        # "Not found" is asked again: the server may not have read a new file yet.
        if not answer.partial and answer.status in ("ok", "confirmed"):
            with self._cond:
                if epoch == self._epoch:
                    cache[key] = answer
        return answer

    def _resolution(self, box: Box) -> Resolution:
        path = _anchor_path(box)
        if path and not is_inside(self._root, path):
            return Resolution("broken", reason="outside the workspace")
        box = _normalised(self._root, box)
        key = (box.anchor if box.anchor is not None else "name:" + box.label, box.is_class or box.lookup)
        return self._cached(self._box_cache, key, lambda: resolve(box, self._lsp))

    def _arrow_check(self, arrow, source: Resolution, target: Resolution) -> ArrowCheck:
        if source.location is None or target.location is None:
            return check(arrow, source, target, self._lsp)
        key = (source.location, target.location, arrow.kind)
        return self._cached(self._arrow_cache, key, lambda: check(arrow, source, target, self._lsp))

    def _forget_answers(self) -> None:
        with self._cond:
            self._epoch += 1
            self._box_cache.clear()
            self._arrow_cache.clear()

    def _document_event(self, event: str, document) -> None:
        if event == "change" and document is not None:
            self._forget_answers()

    def _files_changed(self, paths: set[str]) -> None:
        self._forget_answers()
        for diagram in self._keys():
            shown = self.current(diagram)
            if shown is not None and not self._reshown(shown, paths) and any(self._has_language(p) for p in paths):
                self._recheck(diagram)

    def _has_language(self, path: str) -> bool:
        return self._core.languages.code_for_path(path) is not None

    def _reshown(self, shown: Shown, paths: set[str]) -> bool:
        """True when the diagram's own file changed and the diagram was shown again from it."""
        if shown.path not in {workspace_key(self._root, p) for p in paths}:
            return False
        try:
            blocks = self._blocks(shown.path)
        except LookupError:
            return False
        texts = _texts(blocks)
        index = followed(shown.blocks, texts, shown.index)
        if index is None:  # put back after it was gone, say
            index = texts.index(shown.source) if shown.source in texts else -1
        placed = dataclasses.replace(shown, index=index, blocks=texts)
        if index < 0:
            self._keep(placed, f"it is no longer in {shown.path}")
        elif texts[index] == shown.source:
            first_line = blocks[index].first_line
            self._keep(dataclasses.replace(placed, parsed=parse(shown.source, first_line), first_line=first_line), "")
        else:
            report = self._show(blocks[index], shown.diagram, shown.path, index, texts, reshow=True)
            if report["errors"]:
                self._keep(placed, "line {line}: {message}".format(**report["errors"][0]))
            return True
        return False

    def _keep(self, shown: Shown, trouble: str) -> None:
        """The same drawing, whose block may have moved."""
        with self._cond:
            if not self._is_current(shown):
                return
            state = self._diagrams[shown.diagram]
            state.shown, state.trouble = shown, trouble
        self._notify(shown.diagram)

    def _report_checks(self, state: _State | None) -> dict:
        if state is None:
            return _checks("none", [], [], [], [], [], [], False, [])
        shown = state.shown
        boxes = [(b, state.boxes[b.id]) for b in shown.parsed.boxes if b.id in state.boxes]
        arrows = [(a, state.arrows[(a.source, a.target, a.n)]) for a in shown.parsed.arrows if (a.source, a.target, a.n) in state.arrows]
        partial = state.finished < shown.run or any(r.partial for _, r in (*boxes, *arrows))
        return _checks(
            "ok",
            [_broken(b, r) for b, r in boxes if r.status == "broken"],
            [_ambiguous(b, r) for b, r in boxes if r.status == "ambiguous"],
            [_unconfirmed(a) for a, r in arrows if r.status == "unconfirmed"],
            [_unknown_box(b, r) for b, r in boxes if r.status == "unknown"]
            + [_unknown_arrow(a, r) for a, r in arrows if r.status == "unknown"],
            [{"id": b.id, "line": b.line} for b, r in boxes if r.status == "unanchored"],
            [_unchecked(a, r) for a, r in arrows if r.status == "unchecked"],
            partial,
            _long_labels(shown.parsed.boxes),
        )

    def _box_selection(self, state: _State, box: Box) -> dict:
        found = state.boxes.get(box.id)
        location = found.location if found else None
        line = location.range.start.line + 1 if location and found.kind != "file" else None
        return {
            "kind": "box",
            "id": box.id,
            "label": box.label,
            "anchor": box.anchor,
            "path": location.path if location else None,
            "line": line,
            "mermaid_line": box.line,
            "check": found.status if found else "pending",
        }

    def _arrow_selection(self, state: _State, arrow) -> dict:
        found = state.arrows.get((arrow.source, arrow.target, arrow.n))
        return {
            "kind": "arrow",
            "from": arrow.source,
            "to": arrow.target,
            "n": arrow.n,
            "label": arrow.label,
            "mermaid_line": arrow.line,
            "check": found.status if found else "pending",
        }


def _texts(blocks: list[Block]) -> tuple[str, ...]:
    return tuple(block.text for block in blocks)


def _kept_selection(selection: tuple[str, object], parsed: Parsed) -> tuple[str, object]:
    kind, key = selection
    arrows = {(a.source, a.target, a.n) for a in parsed.arrows}
    if (kind == "box" and key in {b.id for b in parsed.boxes}) or (kind == "arrow" and key in arrows):
        return kind, key
    return "none", None


def _checks(status, broken, ambiguous, unconfirmed, unknown, unanchored, unchecked, partial, long_labels) -> dict:
    return {
        "status": status,
        "broken": broken,
        "ambiguous": ambiguous,
        "unconfirmed": unconfirmed,
        "unknown": unknown,
        "unanchored": unanchored,
        "unchecked": unchecked,
        "partial": partial,
        "long_labels": long_labels,
    }


def _long_labels(boxes: tuple[Box, ...]) -> list[dict]:
    counted = ((box, len(card_lines(box.label))) for box in boxes)
    return [{"id": box.id, "line": box.line, "lines": n} for box, n in counted if n > CARD_LINES]


def _broken(box: Box, r: Resolution) -> dict:
    return {"id": box.id, "line": box.line, "anchor": box.anchor or box.label, "reason": r.reason}


def _ambiguous(box: Box, r: Resolution) -> dict:
    return {
        "id": box.id,
        "line": box.line,
        "anchor": box.anchor or box.label,
        "others": [_where(o) for o in r.others],
    }


def _unconfirmed(arrow) -> dict:
    return {"from": arrow.source, "to": arrow.target, "n": arrow.n, "line": arrow.line, "kind": arrow.kind}


def _unchecked(arrow, r: ArrowCheck) -> dict:
    return {"from": arrow.source, "to": arrow.target, "n": arrow.n, "line": arrow.line, "reason": r.reason}


def _unknown_box(box: Box, r: Resolution) -> dict:
    return {"id": box.id, "line": box.line, "reason": r.reason}


def _unknown_arrow(arrow, r: ArrowCheck) -> dict:
    return {"from": arrow.source, "to": arrow.target, "n": arrow.n, "line": arrow.line, "reason": r.reason}


def activate(core: Core):
    plugin = DiagramsPlugin(core)
    core.diagrams = plugin
    return plugin.stop
