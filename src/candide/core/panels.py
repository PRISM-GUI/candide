from collections.abc import Callable
from dataclasses import dataclass

_AREAS = ("left", "center", "right", "bottom")

# PRISM dock sizes are preferred pixels, not relative weights, so the
# 1 : 4 : 1.5 and 3 : 1 ratios are expressed on a 240 px base.
_SIDE_SIZES = {"left": 240.0, "center": 960.0, "right": 360.0}
_TOP_SIZE = 720.0
_BOTTOM_SIZE = 140.0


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


def shown(layout: dict, name: str) -> dict:
    """`layout` (a dock layout as nested dicts) with panel `name`'s tab shown in its group."""
    if name in layout.get("panels", []):
        return {**layout, "active": layout["panels"].index(name)}
    return {**layout, "parts": [shown(part, name) for part in layout.get("parts", [])]}


def _group(*panels: str) -> dict:
    return {"panels": list(panels), "active": 0, "vertical": False, "sizes": [], "parts": []}


def holds(node: dict, name: str) -> bool:
    """Whether panel `name` is docked somewhere in `node` (a dock layout as nested dicts)."""
    return name in node["panels"] or any(holds(part, name) for part in node["parts"])


def hidden(layout: dict, name: str) -> tuple[dict, list[str]]:
    """`layout` without panel `name`, and the panels that shared its group: where it goes back.
    A group left empty goes too; a split left with one part becomes that part."""
    mates: list[str] = []

    def remove(node: dict) -> dict | None:
        nonlocal mates
        if name in node["panels"]:
            mates = [panel for panel in node["panels"] if panel != name]
            if not mates:
                return None
            shown_name = node["panels"][node["active"]]
            active = mates.index(shown_name) if shown_name in mates else min(node["active"], len(mates) - 1)
            return {**node, "panels": mates, "active": active}
        parts = [remove(part) for part in node["parts"]]
        keep = [index for index, part in enumerate(parts) if part is not None]
        if not node["parts"] or len(keep) == len(parts):
            return {**node, "parts": parts} if node["parts"] else node
        if not keep:
            return None
        if len(keep) == 1:
            return parts[keep[0]]
        sizes = [node["sizes"][index] for index in keep] if node["sizes"] else []
        return {**node, "parts": [parts[index] for index in keep], "sizes": sizes}

    return remove(layout) or {**_group(), "panels": []}, mates


def placed(layout: dict, name: str, mates: list[str], beside: str) -> dict:
    """`layout` with panel `name` back: in the group of one of its `mates`, shown; else in a column
    of its own right of the group holding panel `beside` (the documents)."""
    mate = next((panel for panel in mates if holds(layout, panel)), None)
    if mate is not None:
        return _into_group_of(layout, mate, name)
    return _column_after(layout, beside, name) if holds(layout, beside) else layout


def _into_group_of(node: dict, mate: str, name: str) -> dict:
    if mate in node["panels"]:
        panels = [*node["panels"], name]
        return {**node, "panels": panels, "active": len(panels) - 1}
    return {**node, "parts": [_into_group_of(part, mate, name) for part in node["parts"]]}


def _column_after(node: dict, beside: str, name: str) -> dict:
    column = _group(name)
    if beside in node["panels"]:  # no side-by-side split holds it: make one
        return {**_group(), "panels": [], "parts": [node, column],
                "sizes": [_SIDE_SIZES["center"], _SIDE_SIZES["right"]]}
    for index, part in enumerate(node["parts"]):
        if beside in part["panels"] and not node["vertical"]:
            sizes = node["sizes"]
            return {
                **node,
                "parts": [*node["parts"][: index + 1], column, *node["parts"][index + 1 :]],
                "sizes": [*sizes[: index + 1], _SIDE_SIZES["right"], *sizes[index + 1 :]] if sizes else [],
            }
    return {**node, "parts": [_column_after(part, beside, name) if holds(part, beside) else part
                              for part in node["parts"]]}
