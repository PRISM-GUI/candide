"""The Outline panel: what the shown file is made of, followed by the caret. A double click goes there."""

from __future__ import annotations

import threading
from concurrent.futures import Future

from prism import icons

from candide.core.outline import HEADING, Entry, at_line, headings, outline, sections, titles
from candide.core.xml_outline import elements, is_xml
from candide.ui import panel_icons
from candide.ui.editor_lsp import answer_of
from candide.ui.rst_pages import is_rst

PANEL = "outline"
_PAUSE = 0.6  # after the last letter typed
_WAITS = 1.0  # for a language server that starts, or reads the project
_NO_FILE = "Open a file to see what it is made of"
_NOTHING = "Nothing to show: no class, function or heading in it, or its language server does not say"
_READING = "Its language server reads it\u2026"
_CLOSED_AT_FIRST = ("function", "method", "constructor")
_ICONS = {
    "class": icons.symbol_class, "struct": icons.symbol_structure, "interface": icons.symbol_interface,
    "enum": icons.symbol_enum, "module": icons.symbol_namespace, "namespace": icons.symbol_namespace,
    "package": icons.symbol_namespace, "function": icons.symbol_method, "method": icons.symbol_method,
    "constructor": icons.symbol_method, "field": icons.symbol_field, "property": icons.symbol_property,
    "constant": icons.symbol_constant, "variable": icons.symbol_variable, "enummember": icons.symbol_enum_member,
}


class OutlineSource:
    """What prism.tree_field reads. A node keeps its number, and so stays open, while the file is edited."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []
        self._nodes: list[int] = []  # by entry
        self._entry: dict[int, int] = {}
        self._children: dict[int | None, list[int]] = {None: []}
        self._known: dict[tuple, int] = {}

    def show(self, path: str, entries: list[Entry]) -> None:
        self.entries, self._nodes, self._children = entries, [], {None: []}
        names: dict[tuple, int] = {}
        for entry in entries:
            parent = None if entry.parent is None else self._nodes[entry.parent]
            named = (path, parent, entry.symbol.name)
            names[named] = names.get(named, 0) + 1  # overloads have one name
            node = self._known.setdefault((*named, names[named]), len(self._known))
            self._nodes.append(node)
            self._children[node] = []
            self._children[parent].append(node)
        self._entry = {node: number for number, node in enumerate(self._nodes)}

    def entry(self, node: int) -> Entry | None:
        return self.entries[self._entry[node]] if node in self._entry else None

    def node_at(self, line: int) -> int | None:
        found = at_line(self.entries, line)
        return None if found is None else self._nodes[found]

    def opened_at_first(self) -> list[int]:
        return [node for node, entry in zip(self._nodes, self.entries) if self._children[node] and entry.symbol.kind not in _CLOSED_AT_FIRST]

    def root_count(self) -> int:
        return len(self._children[None])

    def root_at(self, index: int) -> int:
        return self._children[None][index]

    def child_count(self, node: int) -> int:
        return len(self._children.get(node, ()))

    def child_at(self, node: int, index: int) -> int:
        return self._children[node][index]

    def has_children(self, node: int) -> bool:
        return bool(self._children.get(node))

    def parent(self, node: int) -> int | None:
        entry = self.entry(node)
        return None if entry is None or entry.parent is None else self._nodes[entry.parent]

    def label(self, node: int) -> str:
        entry = self.entry(node)
        return "" if entry is None else entry.symbol.name

    def icon(self, node: int) -> str | None:
        entry = self.entry(node)
        return None if entry is None or entry.symbol.kind == HEADING else _ICONS.get(entry.symbol.kind, icons.symbol_misc)


class OutlineSide:
    """Held by the window, `w`: its ol_* fields. UI thread."""

    def __init__(self, window):
        self.w = window
        self._path: str | None = None  # whose outline is shown, or asked for
        self._asked = 0
        self._soon: threading.Timer | None = None
        window.ol_tree.observe_activate(self._go)
        window.core.panels.add(PANEL, "Outline", self.build, area="left", icon=panel_icons.OUTLINE)

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.tree(w.ol_tree, detail=False, filter=True),
                vb.when_empty(w.ol_note),
            )
        )

    def close(self) -> None:
        if self._soon is not None:
            self._soon.cancel()

    def shown(self, path: str | None) -> None:
        """Another file is in front; None for a tab that is no text."""
        if path == self._path:
            return
        self._path = path
        self._show([])
        self._ask()

    def edited(self, path: str) -> None:
        if path == self._path:
            self._ask_soon(_PAUSE)

    def _ask_soon(self, seconds: float) -> None:
        self.close()
        self._soon = threading.Timer(seconds, lambda: self.w._post(self._ask))
        self._soon.daemon = True
        self._soon.start()

    def problems_told(self, path: str) -> None:
        """Its language server has read it: until then it may have had nothing to say."""
        if path == self._path and not self.w.ol_source.entries:
            self._ask()

    def _ask(self) -> None:
        w, path = self.w, self._path
        self._asked += 1
        asked = self._asked
        if path is None or path not in w._documents:
            return
        if path.lower().endswith((".md", ".markdown")):
            self._show(outline(headings(path, w._documents[path].text)))
            return
        if is_rst(path):
            self._show(outline(titles(path, w._documents[path].text)))
            return
        if is_xml(path):
            self._show(outline(elements(path, w._documents[path].text)))
            return
        w.core.code_model.document_symbols_async(path).add_done_callback(lambda done: w._post(lambda: self._answered(asked, path, done)))

    def _answered(self, asked: int, path: str, done: Future) -> None:
        if asked != self._asked:
            return
        told = answer_of(done) or []
        if not told and path.endswith(".tex") and path in self.w._documents:  # without texlab
            told = sections(path, self.w._documents[path].text)
        self._show(outline(told))
        if not told and self.w.core.code_model.settling:
            self.w.ol_note.value = _READING
            self._ask_soon(_WAITS)

    def _show(self, entries: list[Entry]) -> None:
        w = self.w
        is_new = not w.ol_source.entries
        w.ol_source.show(self._path or "", entries)
        w.ol_note.value = _NO_FILE if self._path is None else _NOTHING
        w.ol_tree.refresh()
        if is_new and entries:
            w.ol_tree.expand_all(w.ol_source.opened_at_first())
        self.caret_moved(self._path)

    def caret_moved(self, path: str | None) -> None:
        w = self.w
        if path is None or path != self._path or path not in w._documents:
            return
        node = w.ol_source.node_at(w._documents[path].caret[0])
        if node is not None and node != w.ol_tree.selected:
            w.ol_tree.reveal(node)

    def _go(self, node: int) -> None:
        entry = self.w.ol_source.entry(node)
        if entry is not None:
            self.w._going.jump_to(self.w._here(), entry.symbol.location, "")
