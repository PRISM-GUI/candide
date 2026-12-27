"""The widgets of the window of a program made with PRISM as a tree, beside its picture: what `prism.tree_field` reads."""

from __future__ import annotations

from prism import icons

from candide.core.widget_tree import nested, size_of


class WidgetSource:
    """A node keeps its number while the window is drawn again, and so stays open, as in the Outline panel."""

    def __init__(self) -> None:
        self.widgets: list[dict] = []  # in the order the picture of the window comes with: those around others first
        self._children: dict[int | None, list[int]] = {None: []}
        self._parent: dict[int, int | None] = {}
        self._index: dict[int, int] = {}  # by node: its place in the flat list
        self._node: dict[int, int] = {}  # by place in the flat list
        self._depth: dict[int, int] = {}
        self._known: dict[tuple, int] = {}

    def show(self, program: str, widgets: list[dict]) -> list[int]:
        """The rows to open: those near the top that hold others and were never seen before."""
        seen = len(self._known)
        self.widgets, self._children, self._parent, self._index, self._node, self._depth = widgets, {None: []}, {}, {}, {}, {}
        names: dict[tuple, int] = {}
        for node in nested(widgets):
            parent = None if node.parent is None else self._node[node.parent]
            named = (program, parent, widgets[node.index]["code"])
            names[named] = names.get(named, 0) + 1  # one name can be that of several widgets
            number = self._known.setdefault((*named, names[named]), len(self._known))
            self._node[node.index] = number
            self._index[number] = node.index
            self._parent[number] = parent
            self._depth[number] = 0 if parent is None else self._depth[parent] + 1
            self._children[number] = []
            self._children[parent].append(number)
        return [node for node in self._index if node >= seen and self._children[node] and self._depth[node] <= 2]

    def index(self, node: int) -> int | None:
        """Its place in the flat list, which a click on the picture asks for."""
        return self._index.get(node)

    # What prism.tree_field asks for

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
        return self._parent.get(node)

    def label(self, node: int) -> str:
        return _name(self._code(node))[1]

    def note(self, node: int) -> str:
        """The size; before it, what the name begins with, where the row above does not say it: a row is narrow."""
        before, _last = _name(self._code(node))
        widget = self._widget(node)
        size = "" if widget is None else size_of(widget)
        holder = self._parent.get(node)
        return f"{before}, {size}" if before and (holder is None or self._code(holder) != before) else size

    def icon(self, node: int) -> str:
        return icons.symbol_class if self.has_children(node) else icons.symbol_field

    def _widget(self, node: int) -> dict | None:
        index = self._index.get(node)
        return None if index is None else self.widgets[index]

    def _code(self, node: int) -> str:
        widget = self._widget(node)
        return "" if widget is None else str(widget["code"])


def _name(code: str) -> tuple[str, str]:
    """What stands before the last part of a name, and that part: "Lab" and "rate" of "Lab::rate", or of "Lab.rate"."""
    cut = max(code.rfind("::"), code.rfind("."))
    if cut < 0:
        return "", code
    return code[:cut], code[cut + (2 if code.startswith("::", cut) else 1) :]
