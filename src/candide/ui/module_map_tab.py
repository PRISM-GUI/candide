"""The Module map tab: one folder's view of what uses what, as a drawing or as a matrix. The module map plugin
reads the imports; this shows the folder asked for and reads it again when they change."""

from __future__ import annotations

import concurrent.futures
import math
from collections.abc import Callable

from candide.core.core import NoWindow
from candide.core.location import Location, Position, Range
from candide.core.module_map import FolderView, Node, dependency_order, normalize_folder, way_in, without_outside
from candide.core.module_uses import Use, most_named
from candide.ui.fitted_lists import fitted_tree
from candide.ui.search import Hit
from candide.ui.symbol_graph_panel import Card, Plan, paint, register_family_colors

MODULES_KEY = "modules:"  # its tab among the files; no file in the workspace is named so
MATRIX = "Matrix"
_DIRECTIONS = {"Left to right": "left_to_right", "Top to bottom": "top_to_bottom"}
VIEWS = [*_DIRECTIONS, MATRIX]
_MOST_NAMED = 6
_MOST_USES = 12  # rows of the list of uses: the diagram keeps the rest of the column
_MOST_UNFOLDED = 200  # lines: with more, the files alone are easier to look through
_FINE, _CIRCLE, _ITSELF = "#4f8fd6", "#e05555", "#80808050"


def _title(node: Node) -> str:
    if node.kind == "more":
        return f"+{len(node.folded)} more"
    if node.kind == "outside":
        return node.path
    last = node.path.rsplit("/", 1)[-1]
    return last + "/" if node.kind == "folder" else last


def _paths(node: Node) -> tuple[str, ...]:
    return node.folded or (node.path,)


def _tooltip(node: Node) -> str:
    if node.kind == "file":
        return node.path
    if node.kind == "more":
        return f"{node.files} files"
    return f"{node.path} \u00b7 {node.files} files"


def module_plan(view: FolderView) -> Plan:
    """One card per node of a folder view; the links keep their weights."""
    return Plan(
        tuple(Card(_title(node), "", node.kind, node, _tooltip(node)) for node in view.nodes),
        tuple((source, target) for source, target, _ in view.links),
        (),
        tuple(weight for _, _, weight in view.links),
        dependencies=True,
    )


class MatrixRows:
    """The matrix (a prism.TableSource): a row uses the columns that have a number in it. What uses the others comes
    first, so what is left of the diagonal closes a circle."""

    def __init__(self) -> None:
        self._nodes: list[Node] = []
        self._weights: dict[tuple[int, int], int] = {}
        self._most = 1
        self.changed: Callable[[], None] = lambda: None

    def show(self, view: FolderView) -> None:
        order = dependency_order(len(view.nodes), view.links)
        place = {node: position for position, node in enumerate(order)}
        self._nodes = [view.nodes[node] for node in order]
        self._weights = {(place[source], place[target]): weight for source, target, weight in view.links}
        self._most = max(self._weights.values(), default=1)
        self.changed()

    def node(self, row: int) -> Node | None:
        return self._nodes[row] if 0 <= row < len(self._nodes) else None

    def link(self, row: int, col: int) -> tuple[Node, Node] | None:
        """What uses what, of a cell with a number."""
        return (self._nodes[row], self._nodes[col - 1]) if (row, col - 1) in self._weights else None

    def column_count(self) -> int:
        return len(self._nodes) + 1

    def row_count(self) -> int:
        return len(self._nodes)

    def header(self, col: int) -> str:
        return str(col) if col else "A row uses the columns"

    def column_width(self, col: int) -> float:
        return 36 if col else 240

    def align_right(self, col: int) -> bool:
        return col > 0

    def cell_text(self, row: int, col: int) -> str:
        if col == 0:
            return f"{row + 1}  {_title(self._nodes[row])}"
        return str(self._weights.get((row, col - 1), ""))

    def cell_fill(self, row: int, col: int) -> str | None:
        if col == 0:
            return None
        if row == col - 1:
            return _ITSELF
        weight = self._weights.get((row, col - 1))
        if weight is None:
            return None
        strength = 40 + round(140 * math.log1p(weight) / math.log1p(self._most))
        return f"{_FINE if row < col - 1 else _CIRCLE}{strength:02x}"

    def cell_tooltip(self, row: int, col: int) -> str | None:
        if col == 0:
            return _tooltip(self._nodes[row])
        weight = self._weights.get((row, col - 1))
        user, used = _title(self._nodes[row]), _title(self._nodes[col - 1])
        if weight is None:
            return None if row == col - 1 else f"{user} does not use {used}"
        times = "once" if weight == 1 else f"{weight} times"
        return f"{user} uses {used} {times}" + ("" if row < col - 1 else ": this closes a circle")


class ModuleMap:
    """UI thread only. `spawn(work)` runs `work` on a worker thread; `show_list(flag)` shows the "+K more" list
    under the map (or hides it)."""

    def __init__(
        self,
        core,
        diagram,
        matrix: MatrixRows,
        *,
        open_at: Callable[[Location], None],
        say: Callable[[str], None],
        show_list: Callable[[bool], None],
        more,
        ways: Callable[[bool, bool], None] = lambda _back, _up: None,
        show_uses: Callable[[str, list[Use]], None] = lambda _title, _uses: None,
        spawn: Callable[[Callable[[], None]], object] | None = None,
    ):
        self._core, self._diagram, self._matrix = core, diagram, matrix
        self._open_at, self._say, self._show_list, self._more = open_at, say, show_list, more
        self._ways = ways  # told whether there is a folder to go back to, and one around
        self._show_uses = show_uses  # none: hides those of before
        self._asked: tuple[Node, Node] | None = None  # which uses which, for the list of the uses
        self._nodes: tuple[Node, ...] = ()
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-modules")
        self._spawn = spawn or self._worker.submit
        self.folder: str | None = None  # None: nothing is shown
        self.plan = Plan()
        self._ids: list[int] = []
        self._targets: dict[int, Node] = {}
        self._view: FolderView | None = None
        self._how, self._outside = VIEWS[0], True
        self._before: list[str] = []  # the folders shown before this one
        self._folded: list[str] = []
        self._opening = False  # on the whole project: where its code is, is found then
        self._fit = self._reading = self._read_again = self._closed = False
        self._unsubscribe: Callable[[], None] | None = None
        register_family_colors()
        diagram.on_click(self.clicked)
        diagram.on_activate(self.activated)
        diagram.on_link_click(self.link_clicked)

    def close(self) -> None:
        self._closed = True
        self.leave()
        self._worker.shutdown(wait=False, cancel_futures=True)

    def leave(self) -> None:
        """Its tab was closed: nothing is read until a folder is asked for."""
        self.folder, self._view, self._before = None, None, []
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def card_id(self, index: int) -> int:
        return self._ids[index]

    def show(self, folder: str = "") -> None:
        folder = normalize_folder(folder)
        self._opening = self.folder is None and not folder
        if self.folder is not None and folder != self.folder:
            self._before.append(self.folder)
        self._go(folder)

    def back(self) -> None:
        if self._before:
            self._go(self._before.pop())

    def up(self) -> None:
        if self.folder:
            self.show(self.folder.rpartition("/")[0])

    def look(self, how: str, outside: bool) -> None:
        self._how, self._outside, self._fit = how, outside, True
        self._draw()

    def _go(self, folder: str) -> None:
        self._ways(bool(self._before), bool(folder))
        plugin = self._core.module_map
        if plugin is None:
            self._say("The module map is not available")
            return
        self.folder, self._view, self._fit = folder, None, True
        if self._unsubscribe is None:
            self._unsubscribe = plugin.observe(lambda: self._core.post(self._ask))
        self._show_list(False)
        self.hide_uses()
        self._say("Reading the imports\u2026")
        self._ask()

    def _ask(self) -> None:
        """Reads the folder shown; one read at a time, and once more for what came during it."""
        if self._closed or self.folder is None:
            return
        if self._reading:
            self._read_again = True
            return
        self._reading, folder, opening = True, self.folder, self._opening
        self._spawn(lambda: self._read(folder, opening))

    def _read(self, folder: str, opening: bool) -> None:  # worker thread
        try:
            found = self._core.module_map.view(folder)
            while opening and (inner := way_in(found)) is not None:
                found = self._core.module_map.view(inner)
        except Exception as error:
            found = error
        self._core.post(lambda: self._arrived(folder, found))

    def _arrived(self, folder: str, found: FolderView | Exception) -> None:
        self._reading = False
        if self._closed:
            return
        if folder == self.folder:
            if isinstance(found, Exception):
                self._say(f"Could not read the map: {found}")
            else:
                self.folder, self._view, self._opening = found.folder, found, False
                self._ways(bool(self._before), bool(self.folder))
                self._draw()
        if self._read_again:
            self._read_again = False
            self._ask()

    def _draw(self) -> None:
        if self._view is None:
            return
        view = self._view if self._outside else without_outside(self._view)
        self.plan, self._nodes = module_plan(view), view.nodes
        self._matrix.show(view)
        if self._how != MATRIX:
            self._ids = paint(self._diagram, self.plan, _DIRECTIONS[self._how])
            self._targets = {i: card.target for i, card in zip(self._ids, self.plan.cards)}
            if self._fit:
                self._diagram.fit()
                self._fit = False
        self._say(self._status(view))

    def _status(self, view: FolderView) -> str:
        circles = "; red: closes a circle" if self._how == MATRIX and len(view.links) > 2 else ""  # the diagram has its legend
        partial = "; reading the imports\u2026 the map is not complete" if self._core.module_map.partial else ""
        count = len(view.nodes)
        hint = f". Click a {'number' if self._how == MATRIX else 'link'} to see where one uses the other" if view.links else ""
        return f"{count} module{'' if count == 1 else 's'}{circles}{partial}{hint}"

    def clicked(self, card_id: int) -> None:
        node = self._targets.get(card_id)
        if node is not None and node.kind == "more":
            self._unfold(node)

    def link_clicked(self, link_id: int) -> None:
        if self._view is None:  # another folder is being read
            return
        for user, used in self.plan.links:
            if link_id in self._diagram.links_between(self._ids[user], self._ids[used]):
                self.ask_uses(self._nodes[user], self._nodes[used])
                return

    def ask_uses(self, user: Node, used: Node) -> None:
        self._asked = (user, used)
        self._spawn(lambda: self._read_uses(user, used))

    def hide_uses(self) -> None:
        self._asked = None
        self._show_uses("", [])

    def _read_uses(self, user: Node, used: Node) -> None:  # worker thread
        found = self._core.module_map.places(_paths(user), _paths(used))
        self._core.post(lambda: self._uses_arrived(user, used, found))

    def _uses_arrived(self, user: Node, used: Node, found: list[Use]) -> None:
        if self._asked == (user, used) and not self._closed:
            files = len({use.path for use in found})
            lines = f"{len(found)} line{'' if len(found) == 1 else 's'} of {files} file{'' if files == 1 else 's'}"
            most = ", ".join(f"{name} ({count})" for name, count in most_named(found, _MOST_NAMED))
            self._show_uses(f"{_title(user)} uses {_title(used)} in {lines}" + (f". Most of all: {most}" if most else ""), found)

    def activated(self, card_id: int) -> None:
        self._enter(self._targets.get(card_id))

    def cell_clicked(self, row: int, column: int) -> None:
        if link := self._matrix.link(row, column):
            self.ask_uses(*link)

    def row_activated(self, row: int) -> None:
        self._enter(self._matrix.node(row))

    def _enter(self, node: Node | None) -> None:
        if node is not None and node.kind == "more":
            self._unfold(node)
        elif node is not None:
            self._open(node.path, node.kind == "file")

    def _unfold(self, node: Node) -> None:
        self._folded = list(node.folded)
        self._more.show(self._folded)
        self._show_list(True)

    def more_chosen(self, row: int) -> None:
        if 0 <= row < len(self._folded):
            self._open(self._folded[row])

    def _open(self, path: str, is_file: bool = False) -> None:
        if is_file or (self._core.workspace.root / path).is_file():
            self._open_at(Location(path, Range(Position(0, 0), Position(0, 0))))
        else:
            self.show(path)


class ModuleMapSide:
    """Held by the window, `w`: its mm_* fields."""

    def __init__(self, window):
        self.w = window
        window.mm_more_source.changed = window.mm_more.refresh
        window.mm_rows.changed = window.mm_matrix.refresh
        self.map = ModuleMap(
            window.core,
            window.mm_diagram,
            window.mm_rows,
            open_at=lambda target: window._going.jump_to(window._here(), target, ""),
            say=self._say,
            show_list=lambda shown: setattr(window.mm_listed, "value", shown),
            more=window.mm_more_source,
            ways=self._ways,
            show_uses=self._show_uses,
        )
        window.mm_uses_source.open = window._go_to_hit
        window.mm_uses.observe_activate(window.mm_uses_source.activate)
        window.mm_uses_close.observe(lambda _clicks: self.map.hide_uses())
        self._menu = window._diagram_menu(lambda: window.mm_diagram, "module map")
        window.mm_more.observe_activate(self.map.more_chosen)
        window.mm_matrix.observe_activate(self.map.row_activated)
        window.mm_matrix.observe_cell_click(self.map.cell_clicked)
        window.mm_back.observe(lambda _clicks: self.map.back())
        window.mm_up.observe(lambda _clicks: self.map.up())
        window.mm_view.observe(lambda _view: self._look())
        window.mm_outside.observe(lambda _on: self._look())

    def show(self, folder: str = "") -> None:
        self.w._open_tool_tab(MODULES_KEY)
        self.map.show(folder)

    def show_command(self, folder: str = "") -> None:
        """Shows the module map of `folder` ("" is the workspace) in a tab: which folders and files use which."""
        if not self.w._post(lambda: self.show(folder)):
            raise NoWindow

    def build(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(
                    lambda: (
                        vb.widget(w.mm_back, enabled=w.mm_can_back),
                        vb.widget(w.mm_up, enabled=w.mm_can_up),
                        vb.widget(w.mm_folder),
                        vb.widget(w.mm_view),
                        vb.widget(w.mm_outside),
                    )
                ),
                vb.widget(w.mm_note),
                vb.visible_if(w.mm_drawn, lambda: (vb.diagram(w.mm_diagram), vb.context_menu(self._menu.menu))),
                vb.visible_if(w.mm_as_matrix, lambda: vb.table(w.mm_matrix)),
                vb.visible_if(w.mm_uses_there, lambda: self._build_uses(vb)),
                vb.visible_if(w.mm_listed, lambda: vb.tree(w.mm_more, detail=False, filter=True)),
            )
        )

    def _build_uses(self, vb) -> None:
        w = self.w
        vb.vstack(
            lambda: (
                vb.hstack(lambda: (vb.widget(w.mm_uses_said), vb.widget(w.mm_uses_close))),
                fitted_tree(vb, w.mm_uses, _MOST_USES, detail=False, filter=True),
            )
        )

    def _show_uses(self, title: str, uses: list[Use]) -> None:
        w = self.w
        w.mm_uses_source.show([Hit(use.path, use.line, use.byte, use.text) for use in uses])
        w.mm_uses_said.value = title
        w.mm_uses.refresh()
        files = w.mm_uses_source.files()
        w.mm_uses.expand_all(files if len(uses) <= _MOST_UNFOLDED else files[:1])
        w.mm_uses_there.value = bool(uses)

    def _ways(self, back: bool, up: bool) -> None:
        self.w.mm_can_back.value, self.w.mm_can_up.value = back, up

    def _look(self) -> None:
        w = self.w
        w.mm_as_matrix.value = w.mm_view.value == MATRIX
        w.mm_drawn.value = not w.mm_as_matrix.value
        self.map.look(w.mm_view.value or VIEWS[0], w.mm_outside.value)

    def _say(self, note: str) -> None:
        folder = self.map.folder
        self.w.mm_folder.value = f"{folder}/" if folder else "The whole project"
        self.w.mm_note.value = note
