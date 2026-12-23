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
    head: str  # "arrow" | "triangle" | "diamond" | "open_diamond" | "none"
    label: str
    line: int
    n: int  # order among arrows with the same (source, target), in text order
    span: int = 1  # ranks from source to target: a longer arrow (`---->`) reaches further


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
class ParseError:
    line: int
    message: str


@dataclass(frozen=True)
class Parsed:
    kind: str  # "flowchart" | "class" | "state" | "er" | "mindmap" | "sequence"
    direction: str  # "left_to_right" | "top_to_bottom"
    boxes: tuple[Box, ...]
    arrows: tuple[Arrow, ...]
    groups: tuple[Group, ...]
    errors: tuple[ParseError, ...]
    steps: tuple[Step, ...] = ()  # of a sequence diagram
    spacers: tuple[Arrow, ...] = ()  # `A ~~~ B`: not arrows, they only put B after A
