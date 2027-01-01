import functools
from collections.abc import Callable, Collection
from dataclasses import dataclass

_AREAS = ("left", "center", "right", "bottom")

# PRISM dock sizes are preferred pixels, not relative weights, so the
# 1 : 4 : 1.5 and 3 : 1 ratios are expressed on a 240 px base.
_SIDE_SIZES = {"left": 240.0, "center": 960.0, "right": 360.0}
_TOP_SIZE = 640.0
BOTTOM_SIZE = 300.0


@dataclass(frozen=True)
class _Panel:
    name: str
    title: str
    build: Callable[[object], None]
    area: str
    icon: str


class Panels:
    def __init__(self) -> None:
        self._panels: dict[str, _Panel] = {}
        self._held_back: set[str] = set()
        self._left_out: set[str] = set()

    def add(
        self,
        name: str,
        title: str,
        build: Callable[[object], None],
        area: str = "right",
        icon: str = "",
    ) -> None:
        """`icon`: a Nerd Font glyph, shown before the title while the panel is folded away."""
        if area not in _AREAS:
            raise ValueError(f"unknown panel area {area!r}")
        if name in self._panels:
            raise ValueError(f"panel {name!r} is already registered")
        self._panels[name] = _Panel(name, title, build, area, icon)

    def remove(self, name: str) -> None:
        self._panels.pop(name, None)
        self.let_in(name)

    def hold_back(self, name: str) -> None:
        """The project has no use for it yet: it is nowhere to be seen, until `let_in`."""
        self._held_back.add(name)

    def leave_out(self, name: str) -> None:
        """The same, even where a kept layout has it: it is of a build system the project does not have."""
        self._held_back.add(name)
        self._left_out.add(name)

    def let_in(self, name: str) -> None:
        self._held_back.discard(name)
        self._left_out.discard(name)

    def without_left_out(self, layout: dict) -> dict:
        return functools.reduce(without, [name for name in self._left_out if holds(layout, name)], layout)

    @property
    def left_out(self) -> Collection[str]:
        return self._left_out

    @property
    def held_back(self) -> list[str]:
        return sorted(self._held_back)

    def entries(self) -> list[tuple[str, str, Callable]]:
        return [(panel.name, panel.title, panel.build) for panel in self._panels.values() if panel.name not in self._held_back]

    def dock_panels(self) -> list[tuple[str, str, Callable, str]]:
        """What `vb.dock` takes, once: every panel with its icon, those held back too."""
        return [(panel.name, panel.title, panel.build, panel.icon) for panel in self._panels.values()]

    def placed(
        self, layout: dict, folded: list[dict], elsewhere: Collection[str]
    ) -> tuple[dict, list[dict]]:
        """`layout` (nested dicts) and `folded` (the side bars' panels) with those neither holds put
        by the others of their area: docked, else folded away, else at that side of the window.
        Left out, the dock would put them in its first group, often the open files'.
        `elsewhere`: the closed and floating ones, left alone."""
        for panel in self._panels.values():
            there = {*elsewhere, *self._held_back, *(entry["name"] for entry in folded)}
            if panel.name in there or panel.area == "center" or holds(layout, panel.name):
                continue
            siblings = {other.name for other in self._panels.values() if other.area == panel.area}
            mate = next((entry for entry in folded if entry["name"] in siblings), None)
            if any(holds(layout, name) for name in siblings):
                layout = _beside(layout, siblings, panel.name)
            elif mate is not None:
                folded = [*folded, {**mate, "name": panel.name, "mates": [], "beside": ""}]
            else:
                layout = _at_side(layout, panel.name, panel.area)
        return layout, folded

    def with_documents(self, layout: dict, documents: Collection[str], start: str) -> dict:
        """`layout` whose open files' group stays when nothing in it can open again (an agent's diagram,
        a deleted file): the panel `start` stands in. The files opened next would else join the tools."""
        if any(holds(layout, name) for name in (start, *documents)):
            return layout
        return _stand_in(layout, self._panels, start)

    def out_of_documents(self, layout: dict) -> dict:
        """`layout` without the tool panels that share a group with open files."""
        names = layout.get("panels", [])
        tools = [name for name in names if name in self._panels and self._panels[name].area != "center"]
        if tools and len(tools) < len(names):
            kept = [name for name in names if name not in tools]
            shown_one = names[min(layout.get("active", 0), len(names) - 1)]
            return {**layout, "panels": kept, "active": kept.index(shown_one) if shown_one in kept else 0}
        return {**layout, "parts": [self.out_of_documents(part) for part in layout.get("parts", [])]}

    def default_layout(self, documents: str) -> tuple[dict, list[dict]]:
        """The first start's: `documents`, the panel standing in for the open files, alone in the
        middle, and every tool panel folded away on the side bar of its area."""
        import prism

        centre = [panel.name for panel in self._panels.values() if panel.area == "center"]
        folded = [self._folded(panel) for panel in self._panels.values() if panel.area != "center" and panel.name not in self._held_back]
        return prism.dock_group(documents, *centre), folded

    def _folded(self, panel: _Panel) -> dict:
        """Docked again, it joins the others of its area."""
        mates = [other.name for other in self._panels.values() if other.area == panel.area and other is not panel]
        size = BOTTOM_SIZE if panel.area == "bottom" else _SIDE_SIZES[panel.area]
        return {"name": panel.name, "side": panel.area, "size": size, "mates": mates, "beside": ""}


def holds(layout: dict, name: str) -> bool:
    return name in layout.get("panels", []) or any(holds(part, name) for part in layout.get("parts", []))


def _beside(layout: dict, siblings: Collection[str], name: str) -> dict:
    """With `name` added to the first group showing one of `siblings`; unchanged when none does."""
    if any(panel in siblings for panel in layout.get("panels", [])):
        return {**layout, "panels": [*layout["panels"], name]}
    parts = layout.get("parts", [])
    for index, part in enumerate(parts):
        if (added := _beside(part, siblings, name)) != part:
            return {**layout, "parts": [*parts[:index], added, *parts[index + 1 :]]}
    return layout


def _stand_in(layout: dict, known: Collection[str], name: str) -> dict:
    """With `name` alone in the first group that shows no panel of `known`; unchanged without one."""
    panels = layout.get("panels", [])
    if panels:
        return layout if any(panel in known for panel in panels) else {**layout, "panels": [name], "active": 0}
    parts = layout.get("parts", [])
    for index, part in enumerate(parts):
        if (stood := _stand_in(part, known, name)) != part:
            return {**layout, "parts": [*parts[:index], stood, *parts[index + 1 :]]}
    return layout


def _at_side(layout: dict, name: str, area: str) -> dict:
    """With `name` in a group of its own along that whole side."""
    import prism

    group = prism.dock_group(name)
    if area == "bottom":
        return prism.dock_split(layout, group, vertical=True, sizes=[_TOP_SIZE, BOTTOM_SIZE])
    sizes = [_SIDE_SIZES["center"], _SIDE_SIZES[area]]
    if area == "left":
        return prism.dock_split(group, layout, sizes=sizes[::-1])
    return prism.dock_split(layout, group, sizes=sizes)


def beside(layout: dict, name: str, other: str) -> dict:
    """`layout` with panel `other`, which shares the group of `name`, in a group of its own at its right."""
    import prism

    panels = layout.get("panels", [])
    if name in panels and other in panels:
        rest = [panel for panel in panels if panel != other]
        return prism.dock_split(prism.dock_group(*rest, active=rest.index(name)), prism.dock_group(other), sizes=[1.0, 1.0])
    return {**layout, "parts": [beside(part, name, other) for part in layout.get("parts", [])]}


def across(layout: dict, name: str, documents: Collection[str]) -> dict | None:
    """`layout` with open file `name` in the next group of open files, or in a new one at its right when they are
    all together. None: nothing to be beside of."""
    groups = [group for group in _groups(layout) if _open_panels(group, documents)]
    own = next((at for at, group in enumerate(groups) if name in group["panels"]), None)
    if own is None or (len(groups) == 1 and _open_panels(groups[0], documents) == [name]):
        return None
    if len(groups) == 1:
        return beside(layout, next(other for other in _open_panels(groups[0], documents) if other != name), name)
    neighbour = _open_panels(groups[(own + 1) % len(groups)], documents)[0]
    return shown(_beside(without(layout, name), {neighbour}, name), name)


def _open_panels(group: dict, documents: Collection[str]) -> list[str]:
    """Those of its panels that are open documents."""
    return [name for name in group["panels"] if name in documents]


def _groups(layout: dict) -> list[dict]:
    return [layout] if layout.get("panels") else [group for part in layout.get("parts", []) for group in _groups(part)]


def without(layout: dict, name: str) -> dict:
    if name in layout.get("panels", []):
        kept = [panel for panel in layout["panels"] if panel != name]
        return {**layout, "panels": kept, "active": min(layout.get("active", 0), max(len(kept) - 1, 0))}
    sizes = layout.get("sizes", [])
    parts = [without(part, name) for part in layout.get("parts", [])]
    left = [at for at, part in enumerate(parts) if part.get("panels") or part.get("parts")]
    if len(left) == 1:
        return parts[left[0]]
    return {**layout, "parts": [parts[at] for at in left], "sizes": [sizes[at] for at in left] if len(sizes) == len(parts) else sizes}


def in_one_group(layout: dict, name: str, other: str) -> bool:
    panels = layout.get("panels", [])
    return {name, other} <= set(panels) or any(in_one_group(part, name, other) for part in layout.get("parts", []))


def shown(layout: dict, name: str) -> dict:
    """`layout` (a dock layout as nested dicts) with panel `name`'s tab shown in its group."""
    if name in layout.get("panels", []):
        return {**layout, "active": layout["panels"].index(name)}
    return {**layout, "parts": [shown(part, name) for part in layout.get("parts", [])]}


def panel_names(layout: dict) -> list[str]:
    return [*layout.get("panels", []), *(name for part in layout.get("parts", []) for name in panel_names(part))]


def with_names(layout: dict, names: dict[str, str]) -> dict:
    """`layout` with the panels in `names` called by their new name, each in its place."""
    panels = [names.get(name, name) for name in layout.get("panels", [])]
    return {**layout, "panels": panels, "parts": [with_names(part, names) for part in layout.get("parts", [])]}


def is_shown(layout: dict, name: str) -> bool:
    """Whether panel `name`'s tab is the one its group shows."""
    panels = layout.get("panels", [])
    if name in panels:
        return panels[min(layout.get("active", 0), len(panels) - 1)] == name
    return any(is_shown(part, name) for part in layout.get("parts", []))
