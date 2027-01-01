"""flowchart, graph."""

import re

from candide.core.mermaid.builder import DIRECTION, Builder, common_line
from candide.core.mermaid.text import one_line, shape_label, shape_pattern, text

HEADER = re.compile(rf"^(?:flowchart|graph)(?:-elk)?(?:\s+{DIRECTION})?$")
_ID = r"\w+(?:[-.]\w+)*"
_SUBGRAPH = re.compile(rf"^subgraph(?:\s+(?P<id>{_ID})\s*(?P<shape>{shape_pattern()})|\s+(?P<title>.+))?$")
_NODE = re.compile(
    rf"(?P<id>{_ID})(?:@\{{(?P<data>[^}}]*)\}}|(?P<shape>{shape_pattern()}))?(?::::[\w-]+)?"
)
_DATA_LABEL = re.compile(r'\blabel:\s*("[^"]*"|[^,]+)')
_AND = re.compile(r"\s*&\s*")
_HEAD = r"(?:>|[ox](?=[\s|]))"
# A whole arrow (`-->`, `---`, `-.->`, `==>`, `<-->`, `--o`, longer ones too), or one with its label inside.
ARROW = re.compile(
    rf"\s*(?P<tail><|[ox](?=[-=]))?(?:"
    rf"(?P<line>--+{_HEAD}|---+|==+{_HEAD}|===+|-\.+-{_HEAD}?|~~~+)"
    rf"|(?P<solid>--)\s*(?P<on_solid>[^\s\->].*?)\s*(?P<end_solid>--+{_HEAD}|---+)"
    rf"|(?P<thick>==)\s*(?P<on_thick>[^\s=>].*?)\s*(?P<end_thick>==+{_HEAD}|===+)"
    rf"|(?P<dots>-\.)\s*(?P<on_dots>[^\s\-.].*?)\s*(?P<end_dots>\.+-{_HEAD}?)"
    rf")(?:\s*\|(?P<pipe>\"[^\"]*\"|[^|]*)\|)?\s*",
    re.DOTALL,
)
_LONGEST = 10  # ranks: a rule of a hundred dashes is a slip, not a wish
_STYLES = {"-": ("uses", "solid"), "=": ("uses", "thick"), ".": ("indirect", "dashed")}
# By the bracket, the longer one first, or by the name in `A@{ shape: diam }`; any other is a card.
_DRAWN = (("{{", "card"), ("{", "decision"), ("[(", "store"), ("([", "terminal"), ("((", "terminal"))
_NAMED = {
    **dict.fromkeys(("diam", "diamond", "decision", "question"), "decision"),
    **dict.fromkeys(("cyl", "cylinder", "database", "db"), "store"),
    **dict.fromkeys(("stadium", "terminal", "pill", "circle", "circ", "start", "stop"), "terminal"),
}
_DATA_SHAPE = re.compile(r"\bshape:\s*\"?([\w-]+)")
_PLAIN_SHAPES = ("[", "(")  # what may name a symbol; `([start])` or `[(db)]` do not


def read(b: Builder, stmt: str, line: int) -> bool:
    if stmt.startswith("class ") or common_line(b, stmt, line):
        return True
    if stmt == "end":
        b.close_group(line, "end", "subgraph")
        return True
    return _open_subgraph(b, stmt, line) or _chain(b, stmt, line)


def _open_subgraph(b: Builder, stmt: str, line: int) -> bool:
    m = _SUBGRAPH.match(stmt)
    if m is None:
        return False
    title = " ".join(shape_label(m["shape"]).split()) if m["shape"] else one_line(m["title"] or "")
    b.open_group(m["id"] or title or f"subgraph {len(b.groups) + 1}", title, line)
    return True


def _chain(b: Builder, stmt: str, line: int) -> bool:
    """`A --> B & C -.-> D`: groups of nodes, every one of a group linked to every one of the next."""
    chain = _scan(stmt)
    if chain is None:
        return False
    steps, arrows = chain
    for node in (node for step in steps for node in step):
        b.mention(node["id"], line, _label(node), lookup=_may_name_code(node), shape=_drawn_as(node))
    for before, after, arrow in zip(steps, steps[1:], arrows):
        for source in before:
            for target in after:
                _connect(b, source["id"], target["id"], arrow, line)
    return True


def _scan(stmt: str) -> tuple[list[list[re.Match]], list[re.Match]] | None:
    steps, arrows, pos = [[]], [], 0
    while node := _NODE.match(stmt, pos):
        steps[-1].append(node)
        pos = node.end()
        if pos == len(stmt):
            return steps, arrows
        if more := _AND.match(stmt, pos):
            pos = more.end()
        elif arrow := ARROW.match(stmt, pos):
            arrows.append(arrow)
            steps.append([])
            pos = arrow.end()
        else:
            return None
    return None


def _label(node: re.Match) -> str | None:
    if node["shape"]:
        return shape_label(node["shape"])
    label = _DATA_LABEL.search(node["data"] or "")
    return text(label[1]) if label else None


def _drawn_as(node: re.Match) -> str:
    if named := _DATA_SHAPE.search(node["data"] or ""):
        return _NAMED.get(named[1], "card")
    return next((drawn for bracket, drawn in _DRAWN if (node["shape"] or "").startswith(bracket)), "card")


def _may_name_code(node: re.Match) -> bool:
    shape = node["shape"] or "["
    if shape[0] == "{" and shape[1:2] != "{":  # a question, `{is_thirsty?}`: a word alone in one is a word
        return "_" in shape
    return shape[0] in _PLAIN_SHAPES and shape[1:2] not in ("[", "(", "/", "\\")


def _span(drawn: str) -> int:
    """`-->` and `---` reach the next rank, each sign more one further; in a dotted arrow, each dot more."""
    return min(drawn.count(".") or len(drawn) - 2, _LONGEST)


_HEADS = {">": "arrow", "o": "arrow", "x": "cross"}


def drawn_line(arrow: re.Match) -> str:
    """`-->`, without the label it may hold."""
    return arrow["line"] or arrow["end_solid"] or arrow["end_thick"] or arrow["end_dots"]


def arrow_label(arrow: re.Match) -> str:
    return one_line(arrow["pipe"] or arrow["on_solid"] or arrow["on_thick"] or arrow["on_dots"] or "")


def _connect(b: Builder, source: str, target: str, arrow: re.Match, line: int) -> None:
    drawn = drawn_line(arrow)
    span = _span(drawn)
    if drawn.startswith("~"):
        b.keep_apart(source, target, line, span)
        return
    kind, style = _STYLES["." if "." in drawn else drawn[0]]
    label = arrow_label(arrow)
    head = _HEADS.get(drawn[-1], "none")
    b.connect(source, target, line, kind=kind, style=style, head=head, label=label, span=span)
    if arrow["tail"] and head != "none":
        b.connect(target, source, line, kind=kind, style=style, head=head, span=span)
