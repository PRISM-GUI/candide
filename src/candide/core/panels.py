from collections.abc import Callable, Collection
from dataclasses import dataclass

_AREAS = ("left", "center", "right", "bottom")

# PRISM dock sizes are preferred pixels, not relative weights, so the
# 1 : 4 : 1.5 and 3 : 1 ratios are expressed on a 240 px base.
_SIDE_SIZES = {"left": 240.0, "center": 960.0, "right": 360.0}
_TOP_SIZE = 640.0
_BOTTOM_SIZE = 220.0


@dataclass(frozen=True)
class _Panel:
    name: str
    title: str
    build: Callable[[object], None]
    area: str


class Panels:
    def __init__(self) -> None:
        self._panels: dict[str, _Panel] = {}

    def add(
        self,
        name: str,
        title: str,
        build: Callable[[object], None],
        area: str = "right",
    ) -> None:
        if area not in _AREAS:
            raise ValueError(f"unknown panel area {area!r}")
        if name in self._panels:
            raise ValueError(f"panel {name!r} is already registered")
        self._panels[name] = _Panel(name, title, build, area)

    def entries(self) -> list[tuple[str, str, Callable]]:
        return [
            (panel.name, panel.title, panel.build) for panel in self._panels.values()
        ]

    def with_new(self, layout: dict, elsewhere: Collection[str]) -> dict:
        """`layout` (saved, as nested dicts) with the panels it does not know, those a newer Candide
        added, beside the others of their area. `elsewhere`: the closed, floating and folded away."""
        for panel in self._panels.values():
            if panel.name in elsewhere or holds(layout, panel.name):
                continue
            siblings = {other.name for other in self._panels.values() if other.area == panel.area}
            layout = _beside(layout, siblings, panel.name)
        return layout

    def default_layout(self, documents: str | None = None):
        """Areas around the centre; `documents` names the panel standing in for the open
        files there (they take its place)."""
        import prism

        by_area = {
            area: [panel.name for panel in self._panels.values() if panel.area == area]
            for area in _AREAS
        }
        if documents is not None:
            by_area["center"].insert(0, documents)
        areas = [area for area in ("left", "center", "right") if by_area[area]]
        bottom = by_area["bottom"]
        if not areas and not bottom:
            return prism.dock_split()
        if not areas:
            return prism.dock_split(prism.dock_group(*bottom), vertical=True)
        groups = [prism.dock_group(*by_area[area]) for area in areas]
        top = (
            groups[0]
            if len(groups) == 1
            else prism.dock_split(*groups, sizes=[_SIDE_SIZES[area] for area in areas])
        )
        if not bottom:
            return top
        return prism.dock_split(
            top,
            prism.dock_group(*bottom),
            vertical=True,
            sizes=[_TOP_SIZE, _BOTTOM_SIZE],
        )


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


def shown(layout: dict, name: str) -> dict:
    """`layout` (a dock layout as nested dicts) with panel `name`'s tab shown in its group."""
    if name in layout.get("panels", []):
        return {**layout, "active": layout["panels"].index(name)}
    return {**layout, "parts": [shown(part, name) for part in layout.get("parts", [])]}


def is_shown(layout: dict, name: str) -> bool:
    """Whether panel `name`'s tab is the one its group shows."""
    panels = layout.get("panels", [])
    if name in panels:
        return panels[min(layout.get("active", 0), len(panels) - 1)] == name
    return any(is_shown(part, name) for part in layout.get("parts", []))
