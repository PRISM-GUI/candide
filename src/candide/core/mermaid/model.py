"""What a Mermaid diagram becomes, whatever its type: boxes, arrows between them, and groups of boxes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Box:
    id: str
    label: str  # its lines split by "\n" (Mermaid's <br/>)
    line: int  # of the first mention
    anchor: str | None = None  # the click target, verbatim: "path#symbol", "path", "#symbol"
    members: tuple[str, ...] = ()  # class diagram member lines, in order
    group: str | None = None  # innermost subgraph id
    is_class: bool = False  # declared in a classDiagram
    lookup: bool = True  # a label that is a plain identifier may name a symbol; not so for a state, a step in a (round) shape...
    shape: str = "card"  # "card", "decision", "store" or "terminal" (where something starts or ends)


@dataclass(frozen=True)
class Arrow:
    source: str
    target: str
    kind: str  # "uses" | "indirect" | "extends" | "owns" | "has" | "link" (no use in the code: a transition, say)
    style: str  # "solid" | "dashed" | "thick"
    head: str  # "arrow" | "triangle" | "diamond" | "open_diamond" | "open" | "cross" | "none"
    label: str
    line: int
    n: int  # order among arrows with the same (source, target), in text order
    span: int = 1  # ranks from source to target: a longer arrow (`---->`) reaches further
    both_ways: bool = False
    from_group: str | None = None  # it leaves this whole group: `source` is one of its boxes
    to_group: str | None = None


@dataclass(frozen=True)
class Group:
    id: str
    title: str
    parent: str | None
    line: int
    direction: str | None = None  # its own ("left_to_right" | "top_to_bottom"); None: as around it


@dataclass(frozen=True)
class Step:
    """A row of a sequence diagram, from the top down; the messages are its arrows, in order."""

    kind: str  # "message" | "note" | "frame" | "section" | "end" (of a frame)
    text: str = ""  # a note's, its lines split by "\n", or a title
    source: str = ""  # a note lies over source to target, or beside source
    target: str = ""
    side: str = "over"  # "over" | "left" | "right"


@dataclass(frozen=True)
class Series:
    kind: str  # "bar" | "line"
    name: str  # "" when it has none
    values: tuple[float, ...]


@dataclass(frozen=True)
class Chart:
    """Numbers to draw, in place of boxes and arrows. A pie's are one series of bars, the largest first."""

    kind: str  # "pie" | "xychart"
    title: str = ""
    names: tuple[str, ...] = ()  # one a value, along the x-axis
    series: tuple[Series, ...] = ()
    horizontal: bool = False
    shows_values: bool = False  # a pie's values, beside their shares
    x_title: str = ""
    y_title: str = ""
    x_range: tuple[float, float] | None = None  # in place of the names
    y_range: tuple[float, float] | None = None


@dataclass(frozen=True)
class ParseError:
    line: int
    message: str


@dataclass(frozen=True)
class Parsed:
    kind: str  # "flowchart" | "class" | "state" | "er" | "mindmap" | "sequence" | "timeline" | "pie" | "xychart"
    direction: str  # "left_to_right" | "top_to_bottom"
    boxes: tuple[Box, ...]
    arrows: tuple[Arrow, ...]
    groups: tuple[Group, ...]
    errors: tuple[ParseError, ...]
    steps: tuple[Step, ...] = ()  # of a sequence diagram
    spacers: tuple[Arrow, ...] = ()  # `A ~~~ B`: not arrows, they only put B after A
    chart: Chart | None = None  # of a pie or an xychart, which has nothing else
