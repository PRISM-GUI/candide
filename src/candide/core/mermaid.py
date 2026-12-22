"""A parser for the subset of Mermaid (flowchart and classDiagram) that agents draw for Candide."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Box:
    id: str
    label: str  # its lines split by "\n" (Mermaid's <br/>)
    line: int  # of the first mention
    anchor: str | None = None  # the click target, verbatim: "path#symbol", "path", "#symbol"
    members: tuple[str, ...] = ()  # class diagram member lines, in order
    group: str | None = None  # innermost subgraph id
    is_class: bool = False  # declared in a classDiagram


@dataclass(frozen=True)
class Arrow:
    source: str
    target: str
    kind: str  # "uses" | "indirect" | "extends" | "owns" | "has"
    style: str  # "solid" | "dashed" | "thick"
    head: str  # "arrow" | "triangle" | "diamond" | "open_diamond"
    label: str
    line: int
    n: int  # order among arrows with the same (source, target), in text order


@dataclass(frozen=True)
class Group:
    id: str
    title: str
    parent: str | None
    line: int


@dataclass(frozen=True)
class ParseError:
    line: int
    message: str


@dataclass(frozen=True)
class Parsed:
    kind: str  # "flowchart" | "class"
    direction: str  # "left_to_right" | "top_to_bottom"
    boxes: tuple[Box, ...]
    arrows: tuple[Arrow, ...]
    groups: tuple[Group, ...]
    errors: tuple[ParseError, ...]


@dataclass(frozen=True)
class Block:
    first_line: int  # 1-based line of the block's first text line in the Markdown file
    text: str


# Mermaid's RL and BT only mirror the layout; we draw them as the nearest direction we have.
_DIRECTIONS = {
    "LR": "left_to_right",
    "RL": "left_to_right",
    "TD": "top_to_bottom",
    "TB": "top_to_bottom",
    "BT": "top_to_bottom",
}

_ACCEPTED_HEADERS = "flowchart, graph, classDiagram"
_IDENT = r"[A-Za-z_]\w*"

_FLOW_HEADER = re.compile(rf"^(?:flowchart|graph)(?:\s+(?P<dir>{'|'.join(_DIRECTIONS)}))?$")
_CLASS_HEADER = re.compile(r"^classDiagram$")
_DIRECTION = re.compile(rf"^direction\s+(?P<dir>{'|'.join(_DIRECTIONS)})$")
_IGNORED = re.compile(r"^(?:%%|style\s|classDef\s|linkStyle\s)")
_SUBGRAPH = re.compile(rf'^subgraph\s+(?P<id>{_IDENT})(?:\s*\[\s*"?(?P<title>[^\]"]*)"?\s*\])?$')
_CLICK = re.compile(rf'^click\s+(?P<id>{_IDENT})\s+(?:href\s+)?"(?P<anchor>[^"]*)"(?:\s.*)?$')

# Every shape Mermaid draws a node in; all are a card here. A longer bracket goes before its prefix.
_SHAPES = (
    ("(((", ")))"), ("((", "))"), ("([", "])"), ("[[", "]]"), ("[(", ")]"), ("[/", "/]"), ("[/", "\\]"),
    ("[\\", "\\]"), ("[\\", "/]"), ("{{", "}}"), ("[", "]"), ("(", ")"), ("{", "}"), (">", "]"),
)


def _shape(start: str, end: str) -> str:
    """A label in quotes, which may hold any bracket, or one that ends at the first closing bracket."""
    a, b = re.escape(start), re.escape(end)
    return rf'{a}\s*"[^"]*"\s*{b}|{a}(?:(?!{b})[^"])*{b}'


_NODE = re.compile(
    rf"(?P<id>{_IDENT})(?P<shape>{'|'.join(_shape(*brackets) for brackets in _SHAPES)})?(?::::\w+)?"
)
_BREAK = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)
_STYLE_TAG = re.compile(r"</?(?:b|i|u|em|strong|code|small|sub|sup)>", re.IGNORECASE)
_ENTITY = re.compile(r"#(\d+|[A-Za-z]\w*);")  # Mermaid writes &quot; as #quot; and &#40; as #40;
_ARROW = re.compile(
    r"\s*(?:(?P<tok>-->|==>|-\.->)(?:\|(?P<pipe>[^|]*)\|)?"
    r"|--\s+(?P<solid>.+?)\s+-->|==\s+(?P<thick>.+?)\s+==>|-\.\s+(?P<dotted>.+?)\s+\.->)\s*"
)

_CLASS_BLOCK = re.compile(rf"^class\s+(?P<id>{_IDENT})(?::::\w+)?\s*(?P<open>\{{)?$")
_CLASS_MEMBER = re.compile(rf"^(?P<id>{_IDENT})\s*:\s*(?P<member>.+)$")
_RELATION = re.compile(
    rf"^(?P<left>{_IDENT})\s*(?P<op><\|--|\*--|o--|-->|\.\.>)\s*(?P<right>{_IDENT})(?:\s*:\s*(?P<label>.*))?$"
)
# op -> (reversed, kind, style, head); `Base <|-- Derived` points from Derived to Base
_RELATIONS = {
    "<|--": (True, "extends", "solid", "triangle"),
    "*--": (False, "owns", "solid", "diamond"),
    "o--": (False, "has", "solid", "open_diamond"),
    "-->": (False, "uses", "solid", "arrow"),
    "..>": (False, "uses", "dashed", "arrow"),
}
_FLOW_ARROWS = {
    "-->": ("uses", "solid"),
    "==>": ("uses", "thick"),
    "-.->": ("indirect", "dashed"),
}


@dataclass
class _Builder:
    kind: str = "flowchart"
    direction: str = "top_to_bottom"
    boxes: dict[str, dict] = field(default_factory=dict)
    arrows: list[Arrow] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    errors: list[ParseError] = field(default_factory=list)
    open_groups: list[Group] = field(default_factory=list)
    open_class: tuple[str, int] | None = None

    def error(self, line: int, message: str) -> None:
        self.errors.append(ParseError(line, message))

    def mention(self, id: str, line: int, label: str | None = None) -> dict:
        box = self.boxes.setdefault(
            id,
            dict(
                id=id,
                label=id,
                line=line,
                anchor=None,
                members=[],
                group=self.open_groups[-1].id if self.open_groups else None,
                is_class=self.kind == "class",
                shaped=False,
            ),
        )
        if label is not None and not box["shaped"]:
            box["label"], box["shaped"] = label, True
        return box

    def connect(self, source: str, target: str, line: int, *, kind, style, head, label="") -> None:
        n = sum(1 for a in self.arrows if (a.source, a.target) == (source, target))
        self.arrows.append(Arrow(source, target, kind, style, head, label, line, n))

    def result(self) -> Parsed:
        boxes = tuple(
            Box(**{k: (tuple(v) if k == "members" else v) for k, v in b.items() if k != "shaped"})
            for b in self.boxes.values()
        )
        return Parsed(
            self.kind, self.direction, boxes, tuple(self.arrows), tuple(self.groups), tuple(self.errors)
        )


def _node_label(m: re.Match) -> str | None:
    shape = m.group("shape")
    if shape is None:
        return None
    start, end = next(s for s in _SHAPES if shape.startswith(s[0]) and shape.endswith(s[1]))
    return _text(shape[len(start) : -len(end)])


def _text(raw: str) -> str:
    """A label as it reads: no quotes around it, its line breaks, tags and entities resolved."""
    text = raw.strip()
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1].strip()
    text = _STYLE_TAG.sub("", _BREAK.sub("\n", text))
    code = _ENTITY.sub(lambda m: f"&#{m[1]};" if m[1].isdigit() else f"&{m[1]};", text)
    return html.unescape(code).strip()


def _line_of_text(raw: str) -> str:
    return " ".join(_text(raw).split())


def _arrow_fields(m: re.Match) -> tuple[str, str, str]:
    if m.group("tok"):
        kind, style = _FLOW_ARROWS[m.group("tok")]
        return kind, style, _line_of_text(m.group("pipe") or "")
    if m.group("solid"):
        return "uses", "solid", _line_of_text(m.group("solid"))
    if m.group("thick"):
        return "uses", "thick", _line_of_text(m.group("thick"))
    return "indirect", "dashed", _line_of_text(m.group("dotted"))


def _scan_chain(stmt: str):
    """The nodes and arrows of `A --> B -.-> C`, or None when the line is not a chain."""
    nodes, arrows, pos = [], [], 0
    while True:
        node = _NODE.match(stmt, pos)
        if node is None:
            return None
        nodes.append(node)
        pos = node.end()
        if pos == len(stmt):
            return nodes, arrows
        arrow = _ARROW.match(stmt, pos)
        if arrow is None:
            return None
        arrows.append(arrow)
        pos = arrow.end()


def _flow_statement(b: _Builder, stmt: str, line: int) -> bool:
    chain = _scan_chain(stmt)
    if chain is None:
        return False
    nodes, arrows = chain
    for node in nodes:
        b.mention(node.group("id"), line, _node_label(node))
    for (src, dst), arrow in zip(zip(nodes, nodes[1:]), arrows):
        kind, style, label = _arrow_fields(arrow)
        b.connect(src.group("id"), dst.group("id"), line, kind=kind, style=style, head="arrow", label=label)
    return True


def _open_subgraph(b: _Builder, stmt: str, line: int) -> bool:
    m = _SUBGRAPH.match(stmt)
    if m is None:
        return False
    parent = b.open_groups[-1].id if b.open_groups else None
    group = Group(m.group("id"), _line_of_text(m.group("title") or m.group("id")), parent, line)
    b.groups.append(group)
    b.open_groups.append(group)
    return True


def _close_subgraph(b: _Builder, line: int) -> None:
    if b.open_groups:
        b.open_groups.pop()
    else:
        b.error(line, '"end" without a matching "subgraph"')


def _click(b: _Builder, stmt: str, line: int) -> bool:
    m = _CLICK.match(stmt)
    if m is None:
        return False
    b.mention(m.group("id"), line)["anchor"] = m.group("anchor")
    return True


def _class_block(b: _Builder, stmt: str, line: int) -> bool:
    m = _CLASS_BLOCK.match(stmt)
    if m is None:
        return False
    b.mention(m.group("id"), line)
    if m.group("open"):
        b.open_class = (m.group("id"), line)
    return True


def _class_member(b: _Builder, stmt: str, line: int) -> bool:
    m = _CLASS_MEMBER.match(stmt)
    if m is None:
        return False
    b.mention(m.group("id"), line)["members"].append(m.group("member").strip())
    return True


def _relation(b: _Builder, stmt: str, line: int) -> bool:
    m = _RELATION.match(stmt)
    if m is None:
        return False
    reversed_, kind, style, head = _RELATIONS[m.group("op")]
    left, right = m.group("left"), m.group("right")
    b.mention(left, line)
    b.mention(right, line)
    source, target = (right, left) if reversed_ else (left, right)
    b.connect(source, target, line, kind=kind, style=style, head=head, label=(m.group("label") or "").strip())
    return True


def _set_direction(b: _Builder, stmt: str) -> bool:
    m = _DIRECTION.match(stmt)
    if m is None:
        return False
    b.direction = _DIRECTIONS[m.group("dir")]
    return True


def _flow_line(b: _Builder, stmt: str, line: int) -> bool:
    if stmt.startswith("class ") or _IGNORED.match(stmt):
        return True
    if stmt == "end":
        _close_subgraph(b, line)
        return True
    return (
        _set_direction(b, stmt)
        or _open_subgraph(b, stmt, line)
        or _click(b, stmt, line)
        or _flow_statement(b, stmt, line)
    )


def _class_body_line(b: _Builder, stmt: str) -> None:
    if stmt == "}":
        b.open_class = None
    elif stmt and not stmt.startswith("%%"):
        b.boxes[b.open_class[0]]["members"].append(stmt)


def _class_line(b: _Builder, stmt: str, line: int) -> bool:
    if _IGNORED.match(stmt):
        return True
    return (
        _set_direction(b, stmt)
        or _click(b, stmt, line)
        or _class_block(b, stmt, line)
        or _relation(b, stmt, line)
        or _class_member(b, stmt, line)
    )


def _read_header(b: _Builder, stmt: str) -> bool:
    flow, klass = _FLOW_HEADER.match(stmt), _CLASS_HEADER.match(stmt)
    if flow:
        b.direction = _DIRECTIONS.get(flow.group("dir"), "top_to_bottom")
    if klass:
        b.kind = "class"
    return bool(flow or klass)


def _body_line(b: _Builder, stmt: str, line: int) -> None:
    if b.open_class:
        _class_body_line(b, stmt)
        return
    handler = _class_line if b.kind == "class" else _flow_line
    if not handler(b, stmt, line):
        b.error(line, f"cannot read this line: {stmt!r}")


def _finish(b: _Builder) -> Parsed:
    for g in b.open_groups:
        b.error(g.line, f'subgraph "{g.id}" is never closed with "end"')
    if b.open_class:
        b.error(b.open_class[1], f'class "{b.open_class[0]}" is never closed with "}}"')
    return b.result()


def parse(text: str, first_line: int = 1) -> Parsed:
    b = _Builder()
    header_seen = False
    for line, raw in enumerate(text.splitlines(), first_line):
        stmt = raw.strip()
        if not stmt or (stmt.startswith("%%") and not b.open_class):
            continue
        if header_seen:
            _body_line(b, stmt, line)
        elif _read_header(b, stmt):
            header_seen = True
        else:
            b.error(line, f"unknown diagram type {stmt!r}; accepted: {_ACCEPTED_HEADERS}")
            return b.result()
    if not header_seen:
        b.error(first_line, f"no diagram header; accepted: {_ACCEPTED_HEADERS}")
    return _finish(b)


_FENCE = re.compile(r"^\s*```+\s*(?P<lang>\w*)\s*$")


def mermaid_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        fence = _FENCE.match(lines[i])
        if fence is None:
            i += 1
            continue
        end = next((j for j in range(i + 1, len(lines)) if _FENCE.match(lines[j])), len(lines))
        if fence.group("lang") == "mermaid":
            body = lines[i + 1 : end]
            blocks.append(Block(i + 2, "".join(f"{ln}\n" for ln in body)))
        i = end + 1
    return blocks


def block_index_at(markdown: str, line: int) -> int | None:
    """The index of the mermaid block whose lines, fences included, hold `line` (1-based), else None."""
    return next(
        (
            index
            for index, block in enumerate(mermaid_blocks(markdown))
            if block.first_line - 1 <= line <= block.first_line + block.text.count("\n")
        ),
        None,
    )


def is_identifier(label: str) -> bool:
    return re.fullmatch(_IDENT, label) is not None
