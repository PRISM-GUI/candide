"""The Symbol graph panel: the symbol under the caret as a card, its callers and subtypes to the
left, its callees and supertypes to the right, drawn on a PRISM Diagram. Arrows read "calls" and
"extends": a caller or a subtype points at the centre, the centre at its callees and supertypes.
Answers come from the language server one relation at a time; the panel draws what it has when
they arrive."""

from __future__ import annotations

import concurrent.futures
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.diagram_check import ArrowCheck, Resolution
from candide.core.location import Location, Position, Range
from candide.core.mermaid import Arrow, Box, Group
from candide.core.module_map import FolderView, Node, normalize_folder
from candide.core.symbol_graph import Answer, Related, SymbolNode, definition_at
from candide.plugins.diagrams import ArrowKey, Shown
from candide.plugins.symbol_graph import Changes

CAP = 12
CHANGED_CAP = 50
MAX_CODE_BYTES = 2_000_000
RELATIONS = ("callers", "callees", "supertypes", "subtypes")
INCOMING = ("callers", "subtypes")
FAMILY_OF_KIND = {
    "method": "method",
    "constructor": "method",
    "class": "class",
    "struct": "class",
    "interface": "class",
    "enum": "class",
}
FAMILY_COLORS = {
    "function": "#4f8fd6",
    "method": "#7c6fd6",
    "class": "#d6a04f",
    "external": "#7f8794",
    "unavailable": "#a17f7f",
    "more": "#5fa39a",
    "folder": "#4fd67f",
    "file": "#d67f9f",
    "outside": "#7fd6d6",
}
NO_CARET = "Open a file and put the caret on a symbol"


@dataclass(frozen=True)
class More:
    items: tuple[Related, ...]


@dataclass(frozen=True)
class Card:
    title: str
    subtitle: str
    family: str
    target: SymbolNode | More | Node | None = None
    tooltip: str = ""  # where the symbol is (path:line), shown on hover


@dataclass(frozen=True)
class Plan:
    cards: tuple[Card, ...] = ()
    links: tuple[tuple[int, int], ...] = ()
    pinned: tuple[int, ...] = ()
    weights: tuple[int, ...] = ()  # one per link; empty means all 1


@dataclass(frozen=True)
class DiagramCard:
    box_id: str
    title: str
    subtitle: str
    family: str
    tooltip: str
    lines: tuple[str, ...]
    group: str | None
    emphasis: str
    location: Location | None  # where a double click goes


@dataclass(frozen=True)
class DiagramLink:
    key: ArrowKey
    from_: str
    to: str
    label: str
    style: str
    head: str
    emphasis: str


@dataclass(frozen=True)
class DiagramPlan:
    direction: str
    groups: tuple[Group, ...]
    cards: tuple[DiagramCard, ...]
    links: tuple[DiagramLink, ...]


def family_of(node: SymbolNode) -> str:
    return "external" if not node.in_project else FAMILY_OF_KIND.get(node.kind, "function")


def where(location: Location) -> str:
    return f"{location.path}:{location.range.start.line + 1}"


def symbol_card(node: SymbolNode, subtitle: str = "") -> Card:
    return Card(node.name, subtitle, family_of(node), node, where(node.location))


class _Builder:
    def __init__(self) -> None:
        self.cards: list[Card] = []
        self.links: list[tuple[int, int]] = []
        self._seen: dict[tuple, int] = {}

    def card(self, card: Card, once: tuple | None = None) -> int:
        if once is not None and once in self._seen:
            return self._seen[once]
        self.cards.append(card)
        if once is not None:
            self._seen[once] = len(self.cards) - 1
        return len(self.cards) - 1

    def link(self, source: int, target: int) -> None:
        if source != target and (source, target) not in self.links:
            self.links.append((source, target))

    def plan(self, pinned: tuple[int, ...]) -> Plan:
        return Plan(tuple(self.cards), tuple(self.links), pinned)


def _place(node: SymbolNode) -> tuple:
    start = node.location.range.start
    return (node.location.path, start.line, start.character)


def _add_relation(builder: _Builder, centre: int, relation: str, answer: Answer) -> None:
    def attach(index: int) -> None:
        pair = (index, centre) if relation in INCOMING else (centre, index)
        builder.link(*pair)

    if answer.status != "ok":
        attach(builder.card(Card(f"{relation}: not available", answer.reason, "unavailable")))
        return
    for related in answer.items[:CAP]:
        attach(builder.card(symbol_card(related.node), _place(related.node)))
    hidden = answer.items[CAP:]
    if hidden:
        attach(builder.card(Card(f"+{len(hidden)} more", relation, "more", More(hidden))))


def symbol_plan(centre: SymbolNode, answers: dict[str, Answer]) -> Plan:
    builder = _Builder()
    recursive = any(answer.recursive for answer in answers.values())
    index = builder.card(symbol_card(centre, "recursive" if recursive else ""), _place(centre))
    for relation in RELATIONS:
        if relation in answers:
            _add_relation(builder, index, relation, answers[relation])
    return builder.plan((index,))


def changes_plan(changes: Changes) -> tuple[Plan, list[str]]:
    """The changed symbols as pinned cards with their callers; the deleted ones only by name."""
    deleted = [e.name for e in changes.entries if e.node is None]
    builder = _Builder()
    pinned = []
    for entry in (e for e in changes.entries if e.node is not None):
        index = builder.card(symbol_card(entry.node), _place(entry.node))
        pinned.append(index)
        _add_relation(builder, index, "callers", entry.callers)
    return builder.plan(tuple(pinned)), deleted


def _module_title(node: Node) -> str:
    if node.kind == "more":
        return f"+{len(node.folded)} more"
    if node.kind == "outside":
        return node.path
    last = node.path.rsplit("/", 1)[-1]
    return last + "/" if node.kind == "folder" else last


def _module_tooltip(node: Node) -> str:
    if node.kind == "file":
        return node.path
    if node.kind == "more":
        return f"{node.files} files"
    return f"{node.path} · {node.files} files"


def module_plan(view: FolderView) -> Plan:
    """One card per node of a folder view; the links keep their weights."""
    cards = tuple(
        Card(_module_title(node), "", node.kind, node, _module_tooltip(node)) for node in view.nodes
    )
    return Plan(
        cards,
        tuple((source, target) for source, target, _ in view.links),
        (),
        tuple(weight for _, _, weight in view.links),
    )


CARD_EMPHASIS = {"broken": "flagged", "unknown": "muted", "": "muted"}
LINK_EMPHASIS = {"unconfirmed": "flagged", "unknown": "muted", "unchecked": "muted", "": "muted"}
DIAMOND_AT_SOURCE = ("owns", "has")  # `A *-- B` draws B to A, the diamond sits at the head
RESOLVED = ("ok", "ambiguous")


def _card_family(found: Resolution | None) -> str:
    if found is None or found.status not in RESOLVED:
        return "external"
    return "file" if found.kind == "file" else FAMILY_OF_KIND.get(found.kind, "function")


def _card_subtitle(box: Box, found: Resolution | None) -> str:
    if found is None or found.status == "unanchored":
        return ""
    if found.status in RESOLVED:
        return found.location.path if found.kind == "file" else where(found.location)
    return box.anchor or ""


def _card_location(found: Resolution | None) -> Location | None:
    return found.location if found is not None and found.status in RESOLVED else None


def _diagram_card(box: Box, found: Resolution | None) -> DiagramCard:
    reason = found.reason if found is not None else ""
    also = ", ".join(where(o) for o in found.others) if found is not None else ""
    tooltip = "\n".join(part for part in (box.anchor, reason, f"also: {also}" if also else "") if part)
    return DiagramCard(
        box.id,
        box.label,
        _card_subtitle(box, found),
        _card_family(found),
        tooltip,
        box.members,
        box.group,
        CARD_EMPHASIS.get(found.status if found else "", "normal"),
        _card_location(found),
    )


def _diagram_link(arrow: Arrow, checked: ArrowCheck | None) -> DiagramLink:
    status = checked.status if checked is not None else ""
    label = f"{arrow.label} ?".strip() if status == "unconfirmed" else arrow.label
    ends = (arrow.target, arrow.source) if arrow.kind in DIAMOND_AT_SOURCE else (arrow.source, arrow.target)
    return DiagramLink(
        (arrow.source, arrow.target, arrow.n),
        *ends,
        label,
        arrow.style,
        arrow.head,
        LINK_EMPHASIS.get(status, "normal"),
    )


def diagram_plan(
    shown: Shown, boxes: dict[str, Resolution], arrows: dict[ArrowKey, ArrowCheck]
) -> DiagramPlan:
    parsed = shown.parsed
    return DiagramPlan(
        parsed.direction,
        parsed.groups,
        tuple(_diagram_card(b, boxes.get(b.id)) for b in parsed.boxes),
        tuple(_diagram_link(a, arrows.get((a.source, a.target, a.n))) for a in parsed.arrows),
    )


SUMMARY_PARTS = (
    ("broken", "broken"),
    ("ambiguous", "ambiguous"),
    ("unconfirmed", "unconfirmed"),
    ("unknown", "unknown"),
    ("unchecked", "not checked"),
    ("unanchored", "not anchored"),
)


def diagram_summary(report: dict, answered: int, total: int, partial: bool) -> str:
    """One status line on the checks of the diagram on show, from diagram.check's report."""
    if answered < total:
        return f"Diagram: checking… {answered}/{total}"
    parts = [f"{len(report[key])} {word}" for key, word in SUMMARY_PARTS if report[key]]
    wrong = ", ".join(parts) or ("nothing wrong so far" if partial else "all checked")
    return f"Diagram: {wrong}" + ("; still indexing" if partial else "")


def register_family_colors() -> None:
    import prism

    for family, color in FAMILY_COLORS.items():
        prism.set_family_color(family, color)


class MoreSource:
    """The "+K more" list as a flat PRISM TreeSource; `changed` tells the tree to read it again."""

    def __init__(self) -> None:
        self._labels: list[str] = []
        self.changed: Callable[[], None] = lambda: None

    def show(self, labels: list[str]) -> None:
        self._labels = list(labels)
        self.changed()

    def root_count(self) -> int:
        return len(self._labels)

    def root_at(self, index: int) -> int:
        return index

    def child_count(self, node: int) -> int:
        return 0

    def child_at(self, node: int, index: int) -> int:
        raise IndexError(index)

    def label(self, node: int) -> str:
        return self._labels[node]

    def has_children(self, node: int) -> bool:
        return False


class SymbolGraphPanel:
    """UI thread only. `spawn(work)` runs `work` on a worker thread; `caret()` is the editor's
    caret as a Location, `open_at(location)` shows a location in the editor, `show_list(flag)`
    shows the "+K more" list under the graph (or hides it)."""

    def __init__(
        self,
        core,
        plugin,
        diagram,
        *,
        caret: Callable[[], Location | None],
        open_at: Callable[[Location], None],
        say: Callable[[str], None],
        show_list: Callable[[bool], None],
        more: MoreSource,
        reveal: Callable[[], None] = lambda: None,
        spawn: Callable[[Callable[[], None]], object] | None = None,
    ):
        self._core, self._plugin, self._diagram = core, plugin, diagram
        self._caret, self._open_at = caret, open_at
        self._say, self._show_list, self._more = say, show_list, more
        self._reveal = reveal
        self._locating = 0
        self._worker = concurrent.futures.ThreadPoolExecutor(2, thread_name_prefix="candide-graph")
        self._spawn = spawn or self._worker.submit
        # module reads have their own thread: a busy symbol pool must not hold the map back
        self._module_worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-modules")
        self._spawn_module = spawn or self._module_worker.submit
        self.plan = Plan()
        self._ids: list[int] = []
        self._targets: dict[int, object] = {}
        self._more_items: tuple[Related, ...] = ()
        self._module_more: list[str] = []
        self._epoch = 0
        self._node: SymbolNode | None = None
        self._answers: dict[str, Answer] = {}
        self._history: list[tuple] = []
        self._at = -1
        self._held: str | None = None
        self._module_unsubscribe: Callable[[], None] | None = None
        self._modules_pending = False
        self._modules_stale = False
        self._closed = False
        self._redraw_pending = False
        self._fit_next = False
        self._diagrams = getattr(core, "diagrams", None)
        self._diagram_generation = 0
        self._diagram_pending = False
        self._replacing: int | None = None  # the history index a back/forward re-show is for
        self._drawn: DiagramPlan | None = None
        self._diagram_cards: dict[int, DiagramCard] = {}
        self._card_ids: dict[str, int] = {}
        self._link_ids: list[int] = []
        self._link_keys: dict[int, ArrowKey] = {}
        self._diagrams_unsubscribe = (
            self._diagrams.observe(self._diagrams_updated) if self._diagrams is not None else None
        )
        register_family_colors()
        diagram.on_click(self.clicked)
        diagram.on_activate(self.activated)
        diagram.on_link_click(self.link_clicked)

    @property
    def _module_map(self):
        """The module map plugin, or None where the entry point is not installed."""
        return getattr(self._core, "module_map", None)

    def close(self) -> None:
        self._closed = True
        if self._diagrams_unsubscribe is not None:
            self._diagrams_unsubscribe()
            self._diagrams_unsubscribe = None
        if self._module_unsubscribe is not None:
            self._module_unsubscribe()
            self._module_unsubscribe = None
        self._worker.shutdown(wait=False, cancel_futures=True)
        self._module_worker.shutdown(wait=False, cancel_futures=True)
        if self._held is not None:
            self._plugin.drop(self._held)
            self._held = None

    def card_id(self, index: int) -> int:
        return self._ids[index]

    def show_symbol(self) -> None:
        here = self._caret()
        if here is None:
            self._say(NO_CARET)
            return
        self._locate(here)

    def show(self, path: str, line: int, character: int) -> None:
        at = Position(max(line, 0), max(character, 0))
        self._locate(Location(self._plugin.key(path), Range(at, at)))

    def show_changes(self, ref: str = "") -> None:
        self._changes(ref, push=True)

    def show_modules(self, folder: str = "") -> None:
        if self._module_map is None:
            self._say("The module map is not available")
            return
        self._modules(normalize_folder(folder), push=True)

    def back(self) -> None:
        self._walk(self._at - 1)

    def forward(self) -> None:
        self._walk(self._at + 1)

    def show_diagram(self) -> None:
        shown = self._diagrams.current() if self._diagrams is not None else None
        if shown is None:
            self._say("No diagram to show")
            return
        self._arrive(shown)

    def diagram_card_id(self, box_id: str) -> int:
        return self._card_ids[box_id]

    def diagram_link_ids(self) -> list[int]:
        return list(self._link_ids)

    def link_clicked(self, link_id: int) -> None:
        key = self._link_keys.get(link_id)
        if key is not None:
            self._diagrams.select("arrow", key)

    def clicked(self, card_id: int) -> None:
        if card_id in self._diagram_cards:
            self._diagrams.select("box", self._diagram_cards[card_id].box_id)
            return
        target = self._targets.get(card_id)
        if isinstance(target, SymbolNode):
            self._locating += 1
            self._show_list(False)
        elif isinstance(target, More):
            self._module_more = []
            self._more_items = target.items
            self._more.show([f"{r.node.name}  {where(r.node.location)}" for r in target.items])
            self._show_list(True)
        elif isinstance(target, Node) and target.kind == "more":
            self._more_items = ()
            self._module_more = list(target.folded)
            self._more.show(list(target.folded))
            self._show_list(True)

    def activated(self, card_id: int) -> None:
        if card_id in self._diagram_cards:
            location = self._diagram_cards[card_id].location
            if location is not None:
                self._open_at(location)
            return
        target = self._targets.get(card_id)
        if isinstance(target, SymbolNode):
            self._open(target)
        elif isinstance(target, Node) and target.kind != "more":
            self._module_activated(target)
        else:
            self.clicked(card_id)

    def _module_activated(self, node: Node) -> None:
        if node.kind == "file" or (
            node.kind == "outside" and (self._core.workspace.root / node.path).is_file()
        ):
            at = Position(0, 0)
            self._open_at(Location(node.path, Range(at, at)))
        elif node.kind in ("folder", "outside"):
            self.show_modules(node.path)

    def more_chosen(self, row: int) -> None:
        if 0 <= row < len(self._module_more):
            path = self._module_more[row]
            if (self._core.workspace.root / path).is_file():
                at = Position(0, 0)
                self._open_at(Location(path, Range(at, at)))
            else:
                self.show_modules(path)
            return
        if 0 <= row < len(self._more_items):
            self._open(self._more_items[row].node)

    def _open(self, node: SymbolNode) -> None:
        if node.in_project:
            self._centre(node, push=True)
        else:
            self._open_at(node.location)

    def _locate(self, here: Location) -> None:
        here = Location(self._plugin.key(here.path), here.range)
        self._locating += 1
        token = self._locating
        self._hold(here.path)
        self._spawn(lambda: self._define(token, here))

    def _define(self, token: int, here: Location) -> None:
        """Worker thread: the plugin waits for the language server, as the commands do."""
        start = here.range.start
        try:
            found = self._plugin.definition(here.path, start.line, start.character)
        except Exception as error:
            found = error
        self._core.post(lambda: self._located(token, here, found))

    def _located(self, token: int, here: Location, found: Location | Exception | None) -> None:
        if token != self._locating:
            return
        if isinstance(found, Exception):
            self._say(str(found) or type(found).__name__)
            return
        if found is None:
            start = here.range.start
            self._say(f"No symbol at {here.path}:{start.line + 1}:{start.character + 1}")
            return
        if not self._plugin.graph.in_project(found.path):
            self._show_outside(found)
            return
        symbols = self._core.code_model.document_symbols_async(found.path)
        symbols.add_done_callback(
            lambda done: self._core.post(lambda: self._named(token, found, done))
        )

    def _show_outside(self, target: Location) -> None:
        """A definition in a library: its file is not a document, so no server describes it; the
        card is named from the text and not explored further."""
        name = self._text_at(target)
        self._centre(SymbolNode(name, "", target, False), push=True)
        self._say(f"Symbol graph: {name} (outside the project: {target.path})")
        self._reveal()

    def _named(self, token: int, target: Location, done: concurrent.futures.Future) -> None:
        if token != self._locating:
            return
        symbols = [] if done.exception() else done.result()
        symbol = definition_at(symbols, target)
        if symbol is None:
            self._say(f"not a function, method or class: {self._text_at(target)}")
            return
        in_project = self._plugin.graph.in_project(target.path)
        self._centre(SymbolNode(symbol.name, symbol.kind, target, in_project), push=True)
        where_is = "" if in_project else f" (outside the project: {target.path})"
        self._say(f"Symbol graph: {symbol.name}{where_is}")
        self._reveal()

    def _text_at(self, target: Location) -> str:
        text = self._text_of(target.path) or ""
        lines = text.splitlines()
        line = lines[target.range.start.line] if target.range.start.line < len(lines) else ""
        return line[target.range.start.character : target.range.end.character] or target.path

    def _centre(self, node: SymbolNode, push: bool) -> None:
        self._epoch += 1
        epoch = self._epoch
        if push:
            self._push(("centre", node))
        self._node, self._answers = node, {}
        self._hold(node.location.path if node.in_project else None)
        self._draw(symbol_plan(node, {}), fit=True)
        self._show_list(False)
        if node.in_project:  # an outside symbol is shown, not explored
            self._fit_next = True
            for relation in RELATIONS:
                self._ask(epoch, node, relation)

    def _ask(self, epoch: int, node: SymbolNode, relation: str) -> None:
        asked = self._plugin.graph.related_async(node.location, relation)
        asked.add_done_callback(
            lambda done: self._core.post(lambda: self._arrived(epoch, relation, done))
        )

    def _arrived(self, epoch: int, relation: str, done: concurrent.futures.Future) -> None:
        if epoch != self._epoch or self._node is None:
            return
        error = done.exception()  # core settles failures as answers; a provider bug must not stop the redraw
        answer = Answer("unavailable", str(error) or type(error).__name__) if error else done.result()
        self._answers[relation] = answer
        if answer.partial:
            self._say("The language server is still indexing: the graph may be incomplete")
        if not self._redraw_pending:
            self._redraw_pending = True
            self._core.post(lambda: self._redraw(epoch))

    def _redraw(self, epoch: int) -> None:
        """One draw for the answers that came in together; the first one fits the view, the later
        ones leave it where the user put it."""
        self._redraw_pending = False
        if epoch != self._epoch or self._node is None:
            return
        self._draw(symbol_plan(self._node, self._answers), fit=self._fit_next)
        self._fit_next = False

    def _changes(self, ref: str, push: bool) -> None:
        self._epoch += 1
        epoch = self._epoch
        if push:
            self._push(("changes", ref))
        self._reveal()
        self._say("Reading the changed symbols…")
        self._spawn(lambda: self._read_changes(epoch, ref))

    def _read_changes(self, epoch: int, ref: str) -> None:
        changes = self._plugin.changes(ref, limit=CHANGED_CAP)
        self._core.post(lambda: self._changes_read(epoch, changes))

    def _changes_read(self, epoch: int, changes: Changes) -> None:
        if epoch != self._epoch:
            return
        if changes.status != "ok":
            self._say(changes.reason)
            return
        plan, deleted = changes_plan(changes)
        self._node = None
        self._draw(plan, fit=True)
        incomplete = "; still indexing, may be incomplete" if changes.partial else ""
        self._say("Symbol graph: " + _changes_message(len(plan.pinned), deleted) + incomplete)

    def _modules(self, folder: str, push: bool) -> None:
        self._epoch += 1
        epoch = self._epoch
        if push:
            self._push(("folder", folder))
        self._hold(None)  # the folder view needs no file kept open for the language server
        self._locating += 1
        self._module_more = []
        self._observe_modules()
        self._show_list(False)
        self._reveal()
        if self._module_map.partial:
            self._say("Reading imports… the map is partial")
        self._spawn_module(lambda: self._read_modules(epoch, folder))

    def _read_modules(self, epoch: int, folder: str) -> None:
        try:
            view = self._module_map.view(folder)
        except Exception as error:
            self._core.post(lambda: self._modules_failed(epoch, folder, error))
            return
        self._core.post(lambda: self._modules_read(epoch, folder, view))

    def _modules_failed(self, epoch: int, folder: str, error: Exception) -> None:
        self._modules_pending = False
        if self._modules_stale:
            self._modules_redraw()
        if self._closed or epoch != self._epoch:
            return
        self._say(f"Module map: could not read the map ({error})")

    def _modules_read(self, epoch: int, folder: str, view: FolderView) -> None:
        if self._closed or epoch != self._epoch:
            return
        self._node = None
        self._draw(module_plan(view), fit=True)
        self._say_modules(folder, view)

    def _say_modules(self, folder: str, view: FolderView) -> None:
        partial = "; reading imports… the map is partial" if self._module_map.partial else ""
        self._say(f"Module map: {folder or 'workspace'} — {len(view.nodes)} modules{partial}")

    def _observe_modules(self) -> None:
        if self._module_unsubscribe is None and self._module_map is not None:
            self._module_unsubscribe = self._module_map.observe(self._modules_updated)

    def _modules_updated(self) -> None:  # worker thread
        if self._closed:
            return
        self._core.post(self._modules_redraw)

    def _modules_redraw(self) -> None:
        if self._closed:
            return
        if self._modules_pending:
            self._modules_stale = True  # read again once the running read ends
            return
        self._modules_stale = False
        if not self._history or self._history[self._at][0] != "folder":
            return
        self._modules_pending = True
        epoch = self._epoch
        folder = self._history[self._at][1]
        self._spawn_module(lambda: self._modules_reread(epoch, folder))

    def _modules_reread(self, epoch: int, folder: str) -> None:
        try:
            view = self._module_map.view(folder)
        except Exception as error:
            self._core.post(lambda: self._modules_failed(epoch, folder, error))
            return
        self._core.post(lambda: self._modules_redrawn(epoch, folder, view))

    def _modules_redrawn(self, epoch: int, folder: str, view: FolderView) -> None:
        self._modules_pending = False
        if self._modules_stale:
            self._modules_redraw()
        if self._closed or epoch != self._epoch:
            return
        self._draw(module_plan(view), fit=False)
        self._say_modules(folder, view)

    def _diagrams_updated(self) -> None:  # worker thread
        if self._closed or self._diagram_pending:
            return
        self._diagram_pending = True
        self._core.post(self._diagrams_changed)

    def _diagrams_changed(self) -> None:
        self._diagram_pending = False
        shown = self._diagrams.current()
        if self._closed or shown is None:
            return
        if shown.generation != self._diagram_generation:
            self._arrive(shown)
        elif self._viewing_diagram():
            self._draw_diagram(shown, fit=False)

    def _viewing_diagram(self) -> bool:
        return bool(self._history) and self._history[self._at][0] == "diagram"

    def _arrive(self, shown: Shown) -> None:
        """A diagram nobody has seen yet takes the panel over; one shown again by back/forward
        replaces its history entry instead of adding one."""
        self._diagram_generation = shown.generation
        replacing, self._replacing = self._replacing, None
        if replacing is not None and replacing != self._at:
            return  # the user moved on while the re-show was running
        if replacing is not None:
            self._history[self._at] = ("diagram", shown)
        elif not self._holds(shown):
            self._push(("diagram", shown))
        self._reveal()
        self._draw_diagram(shown, fit=True)

    def _holds(self, shown: Shown) -> bool:
        if not self._history:
            return False
        kind, value = self._history[self._at]
        return kind == "diagram" and value.generation == shown.generation

    def _reshow(self, shown: Shown, previous: int) -> None:
        self._replacing = self._at
        report = (
            self._diagrams.show_file(shown.path, shown.index)
            if shown.path is not None
            else self._diagrams.show(shown.source)
        )
        if report.get("status") != "ok":
            self._replacing = None
            self._at = previous
            errors = report.get("errors") or [{"message": "the diagram is not available"}]
            self._say(errors[0]["message"])

    def _say_diagram(self, shown: Shown, boxes: dict, arrows: dict) -> None:
        total = len(shown.parsed.boxes) + len(shown.parsed.arrows)
        report = self._diagrams.check()
        self._say(diagram_summary(report, len(boxes) + len(arrows), total, report["partial"]))

    def _draw_diagram(self, shown: Shown, fit: bool) -> None:
        boxes, arrows = self._diagrams.boxes(), self._diagrams.arrows()
        self._say_diagram(shown, boxes, arrows)
        plan = diagram_plan(shown, boxes, arrows)
        if not fit and plan == self._drawn:
            return  # a selection changed, not the drawing: redrawing would drop PRISM's own state
        self._epoch += 1
        self._locating += 1
        self._node = None
        self._hold(None)
        self._show_list(False)
        self._paint_diagram(plan)
        if fit:
            self._diagram.fit()

    def _paint_diagram(self, plan: DiagramPlan) -> None:
        self._forget_cards()
        self._diagram.clear()
        self._diagram.set_direction(plan.direction)
        groups = self._add_groups(plan.groups)
        self._card_ids = {c.box_id: self._add_card(c, groups) for c in plan.cards}
        self._diagram_cards = {self._card_ids[c.box_id]: c for c in plan.cards}
        self._link_ids = [self._add_link(link) for link in plan.links]
        self._link_keys = {i: link.key for i, link in zip(self._link_ids, plan.links)}
        self._diagram.tidy(pinned={})
        self._drawn = plan

    def _add_groups(self, groups: tuple[Group, ...]) -> dict[str, int]:
        ids: dict[str, int] = {}
        for group in groups:  # the parser lists a subgraph before the ones inside it
            ids[group.id] = self._diagram.add_group(group.title, ids.get(group.parent, 0))
        return ids

    def _add_card(self, card: DiagramCard, groups: dict[str, int]) -> int:
        return self._diagram.add(
            title=card.title,
            subtitle=card.subtitle,
            family=card.family,
            tooltip=card.tooltip,
            lines=list(card.lines),
            group=groups.get(card.group, 0),
            emphasis=card.emphasis,
        )

    def _add_link(self, link: DiagramLink) -> int:
        return self._diagram.connect(
            self._card_ids[link.from_],
            self._card_ids[link.to],
            label=link.label,
            style=link.style,
            head=link.head,
            emphasis=link.emphasis,
        )

    def _forget_cards(self) -> None:
        self._drawn = None
        self.plan = Plan()
        self._ids, self._targets = [], {}
        self._diagram_cards, self._card_ids = {}, {}
        self._link_ids, self._link_keys = [], {}

    def _push(self, entry: tuple) -> None:
        self._history = [*self._history[: self._at + 1], entry]
        self._at = len(self._history) - 1

    def _walk(self, index: int) -> None:
        if not 0 <= index < len(self._history):
            return
        previous, self._at = self._at, index
        self._locating += 1
        kind, value = self._history[index]
        if kind == "centre":
            self._centre(value, push=False)
        elif kind == "folder":
            self._modules(value, push=False)
        elif kind == "diagram":
            self._reshow(value, previous)
        else:
            self._changes(value, push=False)

    def _hold(self, path: str | None) -> None:
        """Keeps `path` open for the language server, and lets go of the one held before."""
        held = path
        if path is not None:
            try:
                self._plugin.hold(path)
            except (OSError, ValueError):  # unreadable or outside the workspace: not held
                held = None
        old, self._held = self._held, held
        if old is not None:
            self._plugin.drop(old)

    def _draw(self, plan: Plan, fit: bool) -> None:
        self._forget_cards()
        self.plan = plan
        self._diagram.clear()
        self._diagram.set_direction("left_to_right")
        self._ids = [
            self._diagram.add(title=c.title, subtitle=c.subtitle, family=c.family, tooltip=c.tooltip)
            for c in plan.cards
        ]
        self._targets = {i: c.target for i, c in zip(self._ids, plan.cards)}
        for (source, target), weight in zip(plan.links, plan.weights or (1,) * len(plan.links), strict=True):
            self._diagram.link(self._ids[source], self._ids[target], weight=weight)
        self._diagram.tidy(pinned={self._ids[i]: 0 for i in plan.pinned})
        if fit:
            self._diagram.fit()

    def _text_of(self, path: str) -> str | None:
        document = self._core.documents.get(path)
        if document is not None:
            return document.text
        file = self._core.workspace.root / path
        try:
            if file.stat().st_size > MAX_CODE_BYTES:
                return None
            return file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None


def _changes_message(count: int, deleted: list[str]) -> str:
    shown = f"{count} changed symbols" if count else "No changed symbols"
    return f"{shown}; deleted: {', '.join(deleted)}" if deleted else shown


def register_commands(core, panel: SymbolGraphPanel) -> None:
    """The panel's commands. They run on a command thread, so each posts to the UI thread."""

    def on_ui(call: Callable[[], None]) -> dict:
        core.post(call)
        return {"status": "ok"}

    @core.commands.command("graph.show_symbol")
    def show_symbol() -> dict:
        """Shows the symbol at the editor's caret in the Symbol graph panel."""
        return on_ui(panel.show_symbol)

    @core.commands.command("graph.show")
    def show(path: str, line: int, character: int) -> dict:
        """Shows the symbol at a position in the Symbol graph panel (0-based line and character)."""
        return on_ui(lambda: panel.show(path, line, character))

    @core.commands.command("graph.show_changes")
    def show_changes(ref: str = "") -> dict:
        """Shows the symbols a git diff touches, with their callers, in the Symbol graph panel.
        `ref` "" is the work tree against HEAD, otherwise that commit."""
        return on_ui(lambda: panel.show_changes(ref))

    @core.commands.command("graph.show_modules")
    def show_modules(folder: str = "") -> dict:
        """Shows the module map of `folder` ("" is the workspace) in the Symbol graph panel."""
        return on_ui(lambda: panel.show_modules(folder))

    @core.commands.command("graph.back")
    def back() -> dict:
        """Goes back to the previous view of the Symbol graph panel."""
        return on_ui(panel.back)

    @core.commands.command("graph.forward")
    def forward() -> dict:
        """Goes forward again in the Symbol graph panel's history."""
        return on_ui(panel.forward)
