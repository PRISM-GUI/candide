"""The diagram being read, and the lines every diagram type shares."""

import re
from dataclasses import dataclass, field, replace

from candide.core.mermaid.model import AnyChart, Arrow, Box, Group, Parsed, ParseError, Step

# Mermaid's RL and BT only mirror the layout; we draw them as the nearest direction we have.
DIRECTIONS = {
    "LR": "left_to_right",
    "RL": "left_to_right",
    "TD": "top_to_bottom",
    "TB": "top_to_bottom",
    "BT": "top_to_bottom",
}
DIRECTION = rf"(?P<dir>{'|'.join(DIRECTIONS)})"
_DIRECTION = re.compile(rf"^direction\s+{DIRECTION}$")
_LOOKS = re.compile(r"^(?:%%|style\s|classDef\s|linkStyle\s|accTitle\b|accDescr\b|title\s)")
_CLICK = re.compile(r'^(?:click|link)\s+(?P<id>[\w.-]+)\s+(?:href\s+)?"(?P<anchor>[^"]*)"(?:\s.*)?$')
_CALLBACK = re.compile(r"^(?:click|callback)\s+[\w.-]+\s+\S")


@dataclass
class Builder:
    kind: str = "flowchart"
    direction: str = "top_to_bottom"
    lookup: bool = True  # what Box.lookup is for a box of this diagram
    boxes: dict[str, dict] = field(default_factory=dict)
    arrows: list[Arrow] = field(default_factory=list)
    spacers: list[Arrow] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    chart: AnyChart | None = None
    settings: str = ""  # what is written above the header: a front matter, `%%{init: ...}%%`
    open_groups: list[Group] = field(default_factory=list)
    open_block: tuple[str, int] | None = None  # the box whose `{ ... }` lines are being read, its line

    def error(self, line: int, message: str) -> None:
        self.errors.append(ParseError(line, message))

    @property
    def group(self) -> str | None:
        return self.open_groups[-1].id if self.open_groups else None

    def mention(self, id: str, line: int, label: str | None = None, *, lookup: bool = True, shape: str = "card") -> dict:
        box = self.boxes.setdefault(
            id,
            dict(
                id=id, label=id, line=line, anchor=None, members=[], group=self.group,
                is_class=self.kind == "class", lookup=self.lookup, shaped=False, shape="card",
            ),
        )
        box["group"] = box["group"] or self.group  # named before its group: Mermaid moves it there
        if label is not None and not box["shaped"]:
            box["label"], box["shaped"] = label or id, True
            box["lookup"] = self.lookup and lookup
        if shape != "card":  # a later plain mention of the box says nothing of its shape
            box["shape"] = shape
        return box

    def connect(self, source: str, target: str, line: int, *, kind="link", style="solid", head="arrow", label="", span=1, both_ways=False) -> None:
        n = sum(1 for a in self.arrows if (a.source, a.target) == (source, target))
        self.arrows.append(Arrow(source, target, kind, style, head, label, line, n, span, both_ways))

    def keep_apart(self, source: str, target: str, line: int, span: int) -> None:
        self.spacers.append(Arrow(source, target, "link", "hidden", "none", "", line, 0, span))

    def turn(self, direction: str) -> None:
        """`direction LR`, of the innermost open group or of the whole diagram."""
        if not self.open_groups:
            self.direction = direction
            return
        turned = replace(self.open_groups[-1], direction=direction)
        self.groups[self.groups.index(self.open_groups[-1])] = turned
        self.open_groups[-1] = turned

    def open_group(self, id: str, title: str, line: int) -> None:
        group = Group(id, title, self.group, line)
        self.groups.append(group)
        self.open_groups.append(group)

    def close_group(self, line: int, closing: str, opening: str) -> None:
        if self.open_groups:
            self.open_groups.pop()
        else:
            self.error(line, f'"{closing}" without a matching "{opening}"')

    def result(self) -> Parsed:
        self._point_into_groups()
        boxes = tuple(
            Box(**{k: (tuple(v) if k == "members" else v) for k, v in b.items() if k != "shaped"})
            for b in self.boxes.values()
        )
        return Parsed(
            self.kind,
            self.direction,
            boxes,
            tuple(self.arrows),
            tuple(self.groups),
            tuple(self.errors),
            tuple(self.steps),
            tuple(self.spacers),
            self.chart,
        )

    def _point_into_groups(self) -> None:
        stand_ins = {g.id: self._boxes_in(g.id) for g in self.groups if g.id in self.boxes}
        stand_ins = {id: inside for id, inside in stand_ins.items() if inside and not self.boxes[id]["shaped"]}
        if not stand_ins:
            return
        for id in stand_ins:
            del self.boxes[id]

        def held(a: Arrow) -> Arrow:
            return replace(
                a,
                source=stand_ins.get(a.source, [a.source])[-1],
                target=stand_ins.get(a.target, [a.target])[0],
                from_group=a.source if a.source in stand_ins else None,
                to_group=a.target if a.target in stand_ins else None,
            )

        self.spacers = [held(a) for a in self.spacers]
        moved, self.arrows = [held(a) for a in self.arrows], []
        for a in moved:
            n = sum(1 for b in self.arrows if (b.source, b.target) == (a.source, a.target))
            self.arrows.append(replace(a, n=n))

    def _boxes_in(self, group: str) -> list[str]:
        parents = {g.id: g.parent for g in self.groups}

        def inside(id: str | None) -> bool:
            for _ in range(len(parents) + 1):
                if id is None or id == group:
                    return id == group
                id = parents.get(id)
            return False

        names = parents.keys()
        return [box["id"] for box in self.boxes.values() if box["id"] not in names and inside(box["group"])]


def is_looks(stmt: str) -> bool:
    return _LOOKS.match(stmt) is not None


def common_line(b: Builder, stmt: str, line: int) -> bool:
    """Looks (ignored), `direction` and `click`, which every diagram type has."""
    if is_looks(stmt):
        return True
    if m := _DIRECTION.match(stmt):
        b.turn(DIRECTIONS[m["dir"]])
        return True
    if m := _CLICK.match(stmt):
        b.mention(m["id"], line)["anchor"] = m["anchor"]
        return True
    return _CALLBACK.match(stmt) is not None
