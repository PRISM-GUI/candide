"""The Symbol graph panel: the symbol under the caret as a card, its callers and supertypes to the
left, its callees and subtypes to the right, drawn on a PRISM Diagram. Answers come from the
language server one relation at a time, so the panel draws what it has each time one arrives."""

from __future__ import annotations

import concurrent.futures
import contextlib
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.location import Location, Position, Range
from candide.core.symbol_graph import Answer, Related, SymbolNode

CAP = 12
CHANGED_CAP = 50
MAX_CODE_BYTES = 2_000_000
RELATIONS = ("callers", "callees", "supertypes", "subtypes")
INCOMING = ("callers", "supertypes")
FAMILY_OF_KIND = {
    "method": "method",
    "constructor": "method",
    "class": "class",
    "struct": "class",
    "interface": "class",
    "enum": "class",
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
    target: SymbolNode | More | None = None


@dataclass(frozen=True)
class Plan:
    cards: tuple[Card, ...] = ()
    links: tuple[tuple[int, int], ...] = ()
    pinned: tuple[int, ...] = ()


def family_of(node: SymbolNode) -> str:
    return "external" if not node.in_project else FAMILY_OF_KIND.get(node.kind, "function")


def where(location: Location) -> str:
    return f"{location.path}:{location.range.start.line + 1}"


def symbol_card(node: SymbolNode, subtitle: str = "") -> Card:
    return Card(node.name, subtitle or where(node.location), family_of(node), node)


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


def raise_panel(node: dict, name: str) -> dict:
    """The dock layout with `name` the shown tab of its group."""
    if name in node.get("panels", []):
        return {**node, "active": node["panels"].index(name)}
    if "parts" in node:
        return {**node, "parts": [raise_panel(part, name) for part in node["parts"]]}
    return node


def symbol_plan(centre: SymbolNode, answers: dict[str, Answer]) -> Plan:
    builder = _Builder()
    recursive = any(answer.recursive for answer in answers.values())
    index = builder.card(symbol_card(centre, "recursive" if recursive else ""), _place(centre))
    for relation in RELATIONS:
        if relation in answers:
            _add_relation(builder, index, relation, answers[relation])
    return builder.plan((index,))


def _node_of(entry: dict) -> SymbolNode:
    at = Position(entry["line"], entry["character"])
    return SymbolNode(
        entry["name"], entry["kind"], Location(entry["path"], Range(at, at)), entry["in_project"]
    )


def _callers_of(entry: dict) -> Answer:
    callers = entry["callers"]
    if callers["status"] != "ok":
        return Answer("unavailable", callers.get("reason", ""))
    return Answer("ok", items=tuple(Related(_node_of(c)) for c in callers["items"]))


def changes_plan(result: dict) -> tuple[Plan, list[str]]:
    """The changed symbols as pinned cards with their callers; the deleted ones only by name."""
    entries = [e for e in result["items"] if not e["deleted"]]
    deleted = [e["name"] for e in result["items"] if e["deleted"]]
    builder = _Builder()
    pinned = []
    for entry in entries:
        node = _node_of(entry)
        index = builder.card(symbol_card(node), _place(node))
        pinned.append(index)
        _add_relation(builder, index, "callers", _callers_of(entry))
    return builder.plan(tuple(pinned)), deleted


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
    swaps the code view for the "+K more" list (or back)."""

    def __init__(
        self,
        core,
        plugin,
        diagram,
        *,
        caret: Callable[[], Location | None],
        open_at: Callable[[Location], None],
        language_of: Callable[[str], str],
        say: Callable[[str], None],
        code,
        show_list: Callable[[bool], None],
        more: MoreSource,
        reveal: Callable[[], None] = lambda: None,
        spawn: Callable[[Callable[[], None]], object] | None = None,
    ):
        self._core, self._plugin, self._diagram = core, plugin, diagram
        self._caret, self._open_at, self._language_of = caret, open_at, language_of
        self._say, self._code, self._show_list, self._more = say, code, show_list, more
        self._reveal = reveal
        self._locating = 0
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-graph")
        self._spawn = spawn or self._worker.submit
        self.plan = Plan()
        self._ids: list[int] = []
        self._targets: dict[int, object] = {}
        self._more_items: tuple[Related, ...] = ()
        self._epoch = 0
        self._node: SymbolNode | None = None
        self._answers: dict[str, Answer] = {}
        self._history: list[tuple] = []
        self._at = -1
        self._held: str | None = None
        diagram.on_click(self.clicked)
        diagram.on_activate(self.activated)

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)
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

    def back(self) -> None:
        self._walk(self._at - 1)

    def forward(self) -> None:
        self._walk(self._at + 1)

    def clicked(self, card_id: int) -> None:
        target = self._targets.get(card_id)
        if isinstance(target, SymbolNode):
            self._show_code(target)
        elif isinstance(target, More):
            self._more_items = target.items
            self._more.show([f"{r.node.name}  {where(r.node.location)}" for r in target.items])
            self._show_list(True)

    def activated(self, card_id: int) -> None:
        target = self._targets.get(card_id)
        if isinstance(target, SymbolNode):
            self._open(target)
        else:
            self.clicked(card_id)

    def more_chosen(self, row: int) -> None:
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
        found = self._core.code_model.definition_async(here)
        found.add_done_callback(
            lambda done: self._core.post(lambda: self._located(token, here, done))
        )

    def _located(self, token: int, here: Location, done: concurrent.futures.Future) -> None:
        if token != self._locating:
            return
        found = [] if done.exception() else done.result()
        if not found:
            start = here.range.start
            self._say(f"No symbol at {here.path}:{start.line + 1}:{start.character + 1}")
            return
        symbols = self._core.code_model.document_symbols_async(found[0].path)
        symbols.add_done_callback(
            lambda done: self._core.post(lambda: self._named(token, found[0], done))
        )

    def _named(self, token: int, target: Location, done: concurrent.futures.Future) -> None:
        if token != self._locating:
            return
        symbols = [] if done.exception() else done.result()
        symbol = next((s for s in symbols if s.location.range.start == target.range.start), None)
        if symbol is None:
            self._say(f"not a function or class: {self._text_at(target)}")
            return
        in_project = self._plugin.graph.in_project(target.path)
        self._centre(SymbolNode(symbol.name, symbol.kind, target, in_project), push=True)
        self._say(f"Symbol graph: {symbol.name}")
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
        self._hold(node.location.path)
        self._draw(symbol_plan(node, {}))
        self._show_code(node)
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
        self._draw(symbol_plan(self._node, self._answers))
        if answer.partial:
            self._say("The language server is still indexing: the graph may be incomplete")

    def _changes(self, ref: str, push: bool) -> None:
        self._epoch += 1
        epoch = self._epoch
        if push:
            self._push(("changes", ref))
        self._reveal()
        self._say("Reading the changed symbols…")
        self._spawn(lambda: self._read_changes(epoch, ref))

    def _read_changes(self, epoch: int, ref: str) -> None:
        result = self._plugin.changed_symbols(ref, limit=CHANGED_CAP)
        self._core.post(lambda: self._changes_read(epoch, result))

    def _changes_read(self, epoch: int, result: dict) -> None:
        if epoch != self._epoch:
            return
        if result["status"] != "ok":
            self._say(result["reason"])
            return
        plan, deleted = changes_plan(result)
        self._node = None
        self._draw(plan)
        self._say("Symbol graph: " + _changes_message(len(plan.pinned), deleted))

    def _push(self, entry: tuple) -> None:
        self._history = [*self._history[: self._at + 1], entry]
        self._at = len(self._history) - 1

    def _walk(self, index: int) -> None:
        if not 0 <= index < len(self._history):
            return
        self._at = index
        kind, value = self._history[index]
        if kind == "centre":
            self._centre(value, push=False)
        else:
            self._changes(value, push=False)

    def _hold(self, path: str) -> None:
        with contextlib.suppress(OSError):  # a file that cannot be opened is only not held
            self._plugin.hold(path)
        old, self._held = self._held, path
        if old is not None:
            self._plugin.drop(old)

    def _draw(self, plan: Plan) -> None:
        self.plan = plan
        self._diagram.clear()
        self._ids = [
            self._diagram.add(title=c.title, subtitle=c.subtitle, family=c.family)
            for c in plan.cards
        ]
        self._targets = {i: c.target for i, c in zip(self._ids, plan.cards)}
        for source, target in plan.links:
            self._diagram.link(self._ids[source], self._ids[target])
        self._diagram.tidy(pinned={self._ids[i]: 0 for i in plan.pinned})
        self._diagram.fit()

    def _show_code(self, node: SymbolNode) -> None:
        self._show_list(False)
        path = node.location.path
        text = self._text_of(path)
        if text is None:
            self._say(f"Cannot read {path}")
            return
        self._code.set_text(text)
        self._code.set_language(self._language_of(path))
        self._code.set_caret(node.location.range.start.line, 0)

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

    @core.commands.command("graph.back")
    def back() -> dict:
        """Goes back to the previous view of the Symbol graph panel."""
        return on_ui(panel.back)

    @core.commands.command("graph.forward")
    def forward() -> dict:
        """Goes forward again in the Symbol graph panel's history."""
        return on_ui(panel.forward)
