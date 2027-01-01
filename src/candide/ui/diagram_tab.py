"""A diagram in an editor tab: the Mermaid diagram the plugin holds under a key, drawn on a PRISM
Diagram with the checks' results, plus the registry that opens, focuses and closes the tabs."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from candide.core.chart_pictures import ChartPicture
from candide.core.diagram_check import ArrowCheck, Resolution
from candide.core.location import Location
from candide.core.mermaid import AnyChart, Arrow, Box, Group, Step, card_lines
from candide.plugins.diagrams import AGENT_DIAGRAM, ArrowKey, Shown
from candide.ui.chart_page import ChartPage, chart_summary
from candide.ui.diagram_export import png_from_svg, png_of
from candide.ui.diagram_legend import CHECKED, FAMILIES, NAMES_NO_CODE
from candide.ui.symbol_graph_panel import FAMILY_OF_KIND, register_family_colors, where

PREFIX = "diagram:"
AGENT = "agent:"
SIGN = "◇ "


def is_diagram_key(key: str) -> bool:
    return key.startswith(PREFIX)


def tab_key(diagram: str) -> str:
    return PREFIX + diagram


def diagram_of(key: str) -> str:
    return key.removeprefix(PREFIX)


def diagram_title(key: str, index: int | None = None) -> str:
    """`◇ name` for a file's diagram (`#n` after it for a Markdown block), `◇ name` for an agent's. `index`: where
    the block is now, from 0; its key keeps the number it was opened under."""
    diagram = diagram_of(key)
    if diagram.startswith(AGENT):
        name = diagram.removeprefix(AGENT)
        return SIGN + ("agent diagram" if name == AGENT_DIAGRAM else name)
    path, hash_, block = diagram.rpartition("#")
    if hash_ and block.replace(".", "").isdigit():
        number = block.partition(".")[0] if index is None or index < 0 else index + 1
        return f"{SIGN}{pathlib.PurePosixPath(path).name} #{number}"
    return SIGN + pathlib.PurePosixPath(diagram).name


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
    shape: str = "card"


@dataclass(frozen=True)
class DiagramLink:
    key: ArrowKey
    from_: str
    to: str
    label: str
    style: str
    head: str
    emphasis: str
    span: int = 1
    both_ways: bool = False
    from_group: str | None = None
    to_group: str | None = None


@dataclass(frozen=True)
class DiagramPlan:
    direction: str
    groups: tuple[Group, ...]
    cards: tuple[DiagramCard, ...]
    links: tuple[DiagramLink, ...]
    sequence: bool = False
    steps: tuple[Step, ...] = ()  # of a sequence: its messages are the links, in order
    spacers: tuple[Arrow, ...] = ()  # not drawn: each keeps its target after its source
    checked: bool = False  # some of its arrows say something of the code


CARD_EMPHASIS = {"broken": "flagged"}  # never muted: a box's words are read, checked or not
LINK_EMPHASIS = {"unconfirmed": "flagged", "unknown": "muted", "unchecked": "muted", "": "muted"}
DIAMOND_AT_SOURCE = ("owns", "has")  # `A *-- B` draws B to A, the diamond sits at the head
RESOLVED = ("ok", "ambiguous")


def _card_family(found: Resolution | None) -> str:
    """No family for a box that names no code: a step, an idea, or an anchor that leads nowhere."""
    if found is not None and found.status == "unknown":
        return "unchecked"
    if found is None or found.status not in RESOLVED:
        return ""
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
    title, *more = card_lines(box.label)
    place = _card_subtitle(box, found)
    hidden = place if more and place != box.anchor else ""  # a line fewer on a card that has several
    tooltip = "\n".join(part for part in (box.anchor, hidden, reason, f"also: {also}" if also else "") if part)
    return DiagramCard(
        box.id,
        title,
        "" if more else place,
        _card_family(found),
        tooltip,
        (*more, *box.members),
        box.group,
        CARD_EMPHASIS.get(found.status if found else "", "normal"),
        _card_location(found),
        box.shape,
    )


def _claims_a_use(arrow: Arrow, boxes: dict[str, Resolution]) -> bool:
    """Whether the arrow says something of the code that may be wrong: not so between a flowchart's steps."""
    ends = (boxes.get(id) for id in (arrow.source, arrow.target))
    return arrow.kind != "link" and not any(end is not None and end.status == "unanchored" for end in ends)


def _named(checked: ArrowCheck | None) -> bool:
    return checked is not None and checked.named


def _diagram_link(arrow: Arrow, checked: ArrowCheck | None, boxes: dict[str, Resolution]) -> DiagramLink:
    status = checked.status if checked is not None else ""
    label = f"{arrow.label} ?".strip() if status == "unconfirmed" else arrow.label
    ends, groups = (arrow.source, arrow.target), (arrow.from_group, arrow.to_group)
    if arrow.kind in DIAMOND_AT_SOURCE:
        ends, groups = ends[::-1], groups[::-1]
    return DiagramLink(
        (arrow.source, arrow.target, arrow.n),
        *ends,
        label,
        arrow.style,
        arrow.head,
        LINK_EMPHASIS.get(status, "normal") if _claims_a_use(arrow, boxes) and not _named(checked) else "normal",
        arrow.span,
        arrow.both_ways,
        *groups,
    )


def diagram_plan(
    shown: Shown, boxes: dict[str, Resolution], arrows: dict[ArrowKey, ArrowCheck]
) -> DiagramPlan:
    parsed = shown.parsed
    return DiagramPlan(
        parsed.direction,
        parsed.groups,
        tuple(_diagram_card(b, boxes.get(b.id)) for b in parsed.boxes),
        tuple(_diagram_link(a, arrows.get((a.source, a.target, a.n)), boxes) for a in parsed.arrows),
        parsed.kind == "sequence",
        parsed.steps,
        parsed.spacers,
        any(_claims_a_use(a, boxes) for a in parsed.arrows),
    )


SUMMARY_PARTS = (
    ("broken", "broken"),
    ("ambiguous", "ambiguous"),
    ("unconfirmed", "unconfirmed"),
    ("unknown", "unknown"),
)


def diagram_summary(report: dict, answered: int, total: int, partial: bool) -> str:
    """One status line on the checks of the diagram on show, from diagram.check's report."""
    if answered < total:
        return f"Diagram: checking… {answered}/{total}"
    parts = [f"{len(report[key])} {word}" for key, word in SUMMARY_PARTS if report[key]]
    loose = _not_checked(len(report["unanchored"]), len(report["unchecked"]))
    good = "nothing wrong so far" if partial else "nothing wrong" if loose else "all checked"
    return f"Diagram: {', '.join(parts) or good}{loose}" + ("; still indexing" if partial else "")


def _not_checked(boxes: int, arrows: int) -> str:
    """What the checks had nothing to compare with: a flowchart's steps, say. Nothing is wrong with it."""
    words = ((boxes, "box", "boxes"), (arrows, "arrow", "arrows"))
    counted = [f"{n} {one if n == 1 else many}" for n, one, many in words if n]
    return f"; {' and '.join(counted)} not checked" if counted else ""


def legend_of(plan: DiagramPlan) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """What the arrows' and the boxes' colours mean; nothing on a drawing that names no code: it has one of each."""
    names_code = any(card.family for card in plan.cards)
    marked = any(card.emphasis != "normal" for card in plan.cards)
    links = CHECKED if plan.checked else CHECKED[1:] if marked else []
    return links, [*FAMILIES, NAMES_NO_CODE] if names_code else []


def paint(diagram, plan: DiagramPlan) -> tuple[dict[str, int], list[int]]:
    """Fills the empty `diagram` with the plan and lays it out: the card of each box, the links in order."""
    diagram.set_direction(plan.direction)
    diagram.set_sequence(plan.sequence)
    diagram.set_legend(*legend_of(plan))
    groups: dict[str, int] = {}
    for group in plan.groups:  # the parser lists a subgraph before the ones inside it
        groups[group.id] = diagram.add_group(group.title, groups.get(group.parent, 0), direction=group.direction)
    cards = {card.box_id: _add_card(diagram, card, groups) for card in plan.cards}
    links = _add_steps(diagram, plan, cards) if plan.sequence else [_add_link(diagram, link, cards, groups) for link in plan.links]
    for spacer in plan.spacers:
        diagram.connect(cards[spacer.source], cards[spacer.target], style="hidden", span=spacer.span)
    diagram.tidy(pinned={})
    return cards, links


def _add_card(diagram, card: DiagramCard, groups: dict[str, int]) -> int:
    return diagram.add(
        title=card.title,
        subtitle=card.subtitle,
        family=card.family,
        tooltip=card.tooltip,
        lines=list(card.lines),
        group=groups.get(card.group, 0),
        emphasis=card.emphasis,
        shape=card.shape,
    )


def _add_steps(diagram, plan: DiagramPlan, cards: dict[str, int]) -> list[int]:
    """A sequence's rows from the top down; its links are the messages, in order."""
    messages = iter(plan.links)
    links = []
    for step in plan.steps:
        if step.kind == "message":
            links.append(_add_link(diagram, next(messages), cards, {}))
        elif step.kind == "note":
            diagram.note(step.text, cards[step.source], cards[step.target], side=step.side)
        elif step.kind == "frame":
            diagram.open_frame(step.text)
        elif step.kind == "section":
            diagram.section(step.text)
        else:
            diagram.close_frame()
    return links


def _add_link(diagram, link: DiagramLink, cards: dict[str, int], groups: dict[str, int]) -> int:
    return diagram.connect(
        cards[link.from_],
        cards[link.to],
        label=link.label,
        style=link.style,
        head=link.head,
        emphasis=link.emphasis,
        span=link.span,
        both_ways=link.both_ways,
        from_group=groups.get(link.from_group, 0),
        to_group=groups.get(link.to_group, 0),
    )


def diagram_picture(plugin, key: str | None, max_side: int) -> bytes | None:
    """The diagram under `key` as its tab draws it, a PNG file; None without one. Drawn on a board
    of its own: the tab's zoom and pan stay the user's."""
    shown = plugin.current(key)
    if shown is None:
        return None
    if shown.parsed.chart is not None:
        return png_from_svg(ChartPicture(shown.parsed.chart), max_side)
    diagram = _prism_diagram()
    paint(diagram, diagram_plan(shown, plugin.boxes(key), plugin.arrows(key)))
    return png_of(diagram, max_side)


class DiagramTab:
    """UI thread only. Draws the diagram the plugin holds under `key` on `diagram`; `say(text)` gets
    the status line each time the checks move on."""

    def __init__(
        self, plugin, key: str, diagram, *,
        open_at: Callable[[Location], None], say: Callable[[str], None],
        show_chart: Callable[[AnyChart | None], None] = lambda chart: None,
    ):
        """`show_chart(chart)`: shows it in place of `diagram`; None: `diagram` again."""
        self._plugin, self.key, self.diagram, self._show_chart = plugin, key, diagram, show_chart
        self._open_at, self._say = open_at, say
        self.summary = ""
        self._generation = 0
        self._drawn: DiagramPlan | None = None
        self._chosen = False  # the user clicked in the drawing: the view is theirs
        self._card_ids: dict[str, int] = {}
        self._cards: dict[int, DiagramCard] = {}
        self._link_ids: list[int] = []
        self._link_keys: dict[int, ArrowKey] = {}
        register_family_colors()
        diagram.on_click(self.clicked)
        diagram.on_activate(self.activated)
        diagram.on_link_click(self.link_clicked)

    def card_id(self, box_id: str) -> int:
        return self._card_ids[box_id]

    def link_ids(self) -> list[int]:
        return list(self._link_ids)

    def clicked(self, card_id: int) -> None:
        self._chosen = True
        if card_id in self._cards:
            self._plugin.select("box", self._cards[card_id].box_id, self.key)

    def link_clicked(self, link_id: int) -> None:
        self._chosen = True
        if link_id in self._link_keys:
            self._plugin.select("arrow", self._link_keys[link_id], self.key)

    def activated(self, card_id: int) -> None:
        self._chosen = True
        card = self._cards.get(card_id)
        if card is not None and card.location is not None:
            self._open_at(card.location)

    def draw(self) -> None:
        shown = self._plugin.current(self.key)
        if shown is None:
            return
        boxes, arrows = self._plugin.boxes(self.key), self._plugin.arrows(self.key)
        self.summary = self._summary(shown, boxes, arrows)
        self._say(self.summary)
        self._show_chart(shown.parsed.chart)
        plan = diagram_plan(shown, boxes, arrows)
        other_text = shown.generation != self._generation
        changed = plan != self._drawn  # a selection is no drawing change: redrawing would drop PRISM's own state
        if other_text:
            self._chosen = False  # of the drawing before
        if other_text or changed:
            self._paint(plan)
        if other_text or (changed and not self._chosen):
            # Another text, or boxes and arrows the checks gave a line: the drawing is another size, and fits the tab
            # again, unless the user moved the view.
            # simplify: a zoom or a pan alone is not told to Candide, which PRISM keeps to itself; a click in the
            # drawing, or on a link, is taken for the user's own view of it.
            self._generation = shown.generation
            self.diagram.fit()

    def _summary(self, shown: Shown, boxes: dict, arrows: dict) -> str:
        if trouble := self._plugin.trouble(self.key):
            return f"Diagram: {trouble}; it is drawn as it was before"
        if shown.parsed.chart is not None:
            return chart_summary(shown.parsed.chart)
        total = len(shown.parsed.boxes) + len(shown.parsed.arrows)
        report = self._plugin.checks(self.key)
        return diagram_summary(report, len(boxes) + len(arrows), total, report["partial"])

    def _paint(self, plan: DiagramPlan) -> None:
        self.diagram.clear()
        self._card_ids, self._link_ids = paint(self.diagram, plan)
        self._cards = {self._card_ids[c.box_id]: c for c in plan.cards}
        self._link_keys = {i: link.key for i, link in zip(self._link_ids, plan.links)}
        self._drawn = plan


class DiagramTabs:
    """UI thread only, but `plugin` calls it from worker threads. One `DiagramTab` per open diagram tab;
    `open_tab(key)` puts a tab in the dock and brings it forward. A tab's status line is a one-line
    document made by `new_document(text)`, shown above its board."""

    def __init__(self, plugin, *, post, open_tab, open_at, new_document, new_diagram=None, menu_for=None, retitle=lambda key: None, light=False):
        """`retitle(key)`: the title of a tab is another one now. `light`: whether the window is, for the charts."""
        self._light = light
        self._plugin, self._post, self._retitle = plugin, post, retitle
        self._titles: dict[str, str] = {}
        self._open_tab, self._open_at, self._new_document = open_tab, open_at, new_document
        self._new_diagram = new_diagram or _prism_diagram
        self._menu_for = menu_for  # (diagram getter, title) -> the ExportMenu of its board
        self._menus: dict[str, object] = {}  # kept past the tab: a board may still show it, and a new tab uses it
        self._tabs: dict[str, DiagramTab] = {}
        self._statuses: dict[str, object] = {}
        self._pages: dict[str, ChartPage] = {}
        self._pending: set[str] = set()
        self._closed = False
        self._unsubscribes = [plugin.observe(self._changed), plugin.observe_shown(self._announced)]

    def close(self) -> None:
        self._closed = True
        for unsubscribe in self._unsubscribes:
            unsubscribe()

    def show_known(self) -> None:
        """Those of the window before, and those shown while there was none."""
        for diagram in self._plugin.known():
            self.show(diagram)

    def title(self, key: str) -> str:
        shown = self._plugin.current(diagram_of(key))
        return diagram_title(key, shown.index if shown is not None else None)

    def keys(self) -> set[str]:
        return set(self._tabs)

    def tab(self, key: str) -> DiagramTab:
        if key not in self._tabs:
            status = self._statuses[key] = self._new_document("")
            self._tabs[key] = DiagramTab(
                self._plugin,
                diagram_of(key),
                self._new_diagram(),
                open_at=self._open_at,
                say=status.set_text,
                show_chart=lambda chart: self._show_chart(key, chart),
            )
        return self._tabs[key]

    def show(self, diagram: str) -> None:
        """Brings the tab of the diagram under the plugin's key `diagram` forward, opening it first."""
        self._draw(tab_key(diagram))
        self._open_tab(tab_key(diagram))

    def build(self, vb, key: str) -> None:
        tab = self.tab(key)
        vb.vstack(lambda: (vb.text_view(self._statuses[key], rows=1), self._board(vb, tab.diagram, key)))

    def _board(self, vb, diagram, key: str) -> None:
        page = self._page(key)
        vb.visible_if(page.hidden, lambda: self._with_menu(vb, key, lambda: vb.diagram(diagram)))
        vb.visible_if(page.shown, lambda: self._with_menu(vb, key, lambda: vb.text_view(page.document)))

    def _with_menu(self, vb, key: str, board: Callable[[], object]) -> None:
        board()
        if self._menu_for is None:
            return
        if key not in self._menus:
            self._menus[key] = self._menu_for(lambda: self._page(key).picture or self.tab(key).diagram, diagram_title(key))
        vb.context_menu(self._menus[key].menu)

    def _page(self, key: str) -> ChartPage:
        if key not in self._pages:
            self._pages[key] = ChartPage(self._new_document(""), self._post, self._light)
        return self._pages[key]

    def set_light(self, light: bool) -> None:
        self._light = light
        for page in self._pages.values():
            page.set_light(light)

    def _show_chart(self, key: str, chart: AnyChart | None) -> None:
        if chart is not None or key in self._pages:
            self._page(key).show(chart)

    def focused(self, key: str) -> None:
        self._plugin.focus(diagram_of(key))

    def closed(self, key: str) -> None:
        if self._tabs.pop(key, None) is not None:
            del self._statuses[key]
            self._titles.pop(key, None)
            self._pages.pop(key, None)
            self._plugin.forget(diagram_of(key))

    def _draw(self, key: str) -> None:
        self.tab(key).draw()
        before, self._titles[key] = self._titles.get(key), self.title(key)
        if before not in (None, self._titles[key]):
            self._retitle(key)

    def _changed(self, diagram: str) -> None:  # worker thread
        if self._closed or diagram in self._pending:
            return
        self._pending.add(diagram)
        self._post(lambda: self._arrived(diagram))

    def _announced(self, diagram: str) -> None:  # worker thread
        if not self._closed:
            self._post(lambda: self._shown(diagram))

    def _shown(self, diagram: str) -> None:
        if not self._closed and self._plugin.current(diagram) is not None:
            self.show(diagram)

    def _arrived(self, diagram: str) -> None:
        self._pending.discard(diagram)
        if self._closed or self._plugin.current(diagram) is None:
            return
        if tab_key(diagram) in self._tabs:
            self._draw(tab_key(diagram))
        else:
            self.show(diagram)


def _prism_diagram():
    import prism

    return prism.Diagram()
