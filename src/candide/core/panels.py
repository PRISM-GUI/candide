from collections.abc import Callable
from dataclasses import dataclass

_AREAS = ("left", "center", "right", "bottom")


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

    def default_layout(self):
        import prism

        by_area = {
            area: [panel.name for panel in self._panels.values() if panel.area == area]
            for area in _AREAS
        }
        middle = [
            prism.dock_group(*by_area[area])
            for area in ("left", "center", "right")
            if by_area[area]
        ]
        bottom = [prism.dock_group(*by_area["bottom"])] if by_area["bottom"] else []
        if middle and bottom:
            return prism.dock_split(prism.dock_split(*middle), *bottom, vertical=True)
        if bottom:
            return prism.dock_split(*bottom, vertical=True)
        return prism.dock_split(*middle)
