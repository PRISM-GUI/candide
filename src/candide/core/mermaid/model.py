"""What a Mermaid diagram becomes, whatever its type: boxes, arrows between them, and groups of boxes."""

from dataclasses import dataclass
from datetime import datetime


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
class Task:
    name: str
    section: str
    start: datetime
    end: datetime
    state: str = "planned"  # "planned" | "active" | "done"
    critical: bool = False
    milestone: bool = False


@dataclass(frozen=True)
class Gantt:
    title: str
    tasks: tuple[Task, ...]
    dated: bool = True  # False: times of a day no one named
    axis_format: str = ""  # as d3 writes dates; "": what suits the length
    tick: tuple[int, str] | None = None  # between two marks of the axis: (2, "week")
    first_day: int = 6  # of a week of `tick`: Sunday
    shows_today: bool = True


@dataclass(frozen=True)
class JourneyStep:
    name: str
    section: str
    score: int  # 0 to 5: how it felt
    actors: tuple[str, ...]


@dataclass(frozen=True)
class Journey:
    title: str
    steps: tuple[JourneyStep, ...]


@dataclass(frozen=True)
class Point:
    name: str
    x: float  # 0 to 1, from the left
    y: float  # 0 to 1, from the bottom


@dataclass(frozen=True)
class Quadrants:
    title: str
    x_ends: tuple[str, str]
    y_ends: tuple[str, str]
    names: tuple[str, str, str, str]  # top right, top left, bottom left, bottom right
    points: tuple[Point, ...]


@dataclass(frozen=True)
class Commit:
    branch: str
    parents: tuple[int, ...]  # places in GitGraph.commits
    id: str = ""  # "" when the text gives none
    message: str = ""
    tags: tuple[str, ...] = ()
    kind: str = "commit"  # "commit" | "highlight" | "reverse" | "merge" | "cherry-pick"


@dataclass(frozen=True)
class GitGraph:
    title: str
    branches: tuple[str, ...]  # in the order they are drawn
    commits: tuple[Commit, ...]
    direction: str = ""  # "LR", "TB" or "BT"; "": none asked


@dataclass(frozen=True)
class Card:
    title: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Column:
    title: str
    cards: tuple[Card, ...]


@dataclass(frozen=True)
class Kanban:
    columns: tuple[Column, ...]


@dataclass(frozen=True)
class Bits:
    name: str
    first: int
    last: int


@dataclass(frozen=True)
class Packet:
    title: str
    fields: tuple[Bits, ...]


@dataclass(frozen=True)
class Flow:
    source: str
    target: str
    value: float


@dataclass(frozen=True)
class Sankey:
    flows: tuple[Flow, ...]  # not in a circle
    coloured_as: str = "source"  # a flow: "source" | "target" | "gradient" (from the one to the other), or "#a1a1a1"
    alignment: str = "justify"  # the names that nothing leaves: "justify" (all at the right) | "left" | "right" | "center"
    shows_values: bool = True
    prefix: str = ""  # of the values
    suffix: str = ""
    colours: tuple[tuple[str, str], ...] = ()  # those asked for some names


@dataclass(frozen=True)
class Radar:
    title: str
    axes: tuple[str, ...]
    curves: tuple[Series, ...]  # a value for each axis
    low: float = 0.0  # in the middle
    high: float | None = None  # at the rim; None: around the values
    ticks: int = 5
    polygon: bool = False  # its rings are; else circles
    has_legend: bool = True


@dataclass(frozen=True)
class Tile:
    """A part of a treemap, and the parts it has."""

    name: str
    value: float = 0.0  # its own, without its parts'
    parts: tuple["Tile", ...] = ()


@dataclass(frozen=True)
class Treemap:
    title: str
    tiles: tuple[Tile, ...]
    form: str = ""  # of the values, as d3 writes numbers
    shows_values: bool = True


@dataclass(frozen=True)
class Service:
    id: str
    label: str
    icon: str = ""  # "cloud" | "database" | "disk" | "internet" | "server", or the name of another
    group: str | None = None
    is_junction: bool = False  # only where wires meet


@dataclass(frozen=True)
class Wire:
    source: str
    target: str
    source_side: str  # "left" | "right" | "up" | "down"
    target_side: str
    label: str = ""
    head_at_source: bool = False
    head_at_target: bool = False
    from_group: str | None = None  # it leaves this group, at the height of `source`
    to_group: str | None = None


@dataclass(frozen=True)
class Architecture:
    title: str
    services: tuple[Service, ...]
    groups: tuple[Group, ...]  # one before those inside it
    wires: tuple[Wire, ...]
    aligned: tuple[tuple[str, tuple[str, ...]], ...] = ()  # "right" or "down", and the services one after the other that way


@dataclass(frozen=True)
class Cell:
    """A block of a block diagram."""

    id: str
    label: str
    span: int = 1  # columns it takes
    shape: str = "box"  # "box" | "round" | "diamond" | "arrow" | "space" (nothing is drawn) | "group"
    points: tuple[str, ...] = ()  # an arrow's ends: "left", "right", "up", "down"
    columns: int = 0  # a group's; 0: all its cells in a row
    cells: tuple["Cell", ...] = ()  # in a group


@dataclass(frozen=True)
class CellLink:
    source: str
    target: str
    label: str
    style: str  # "solid" | "dashed" | "thick"
    has_head: bool
    both_ways: bool


@dataclass(frozen=True)
class Blocks:
    root: Cell
    links: tuple[CellLink, ...]


AnyChart = Chart | Gantt | Journey | Quadrants | GitGraph | Kanban | Packet | Sankey | Blocks | Radar | Treemap | Architecture


@dataclass(frozen=True)
class ParseError:
    line: int
    message: str


@dataclass(frozen=True)
class Parsed:
    kind: str  # "flowchart" | "class" | "state" | "er" | "mindmap" | "sequence" | "timeline" | "pie"... (a chart's)
    direction: str  # "left_to_right" | "top_to_bottom"
    boxes: tuple[Box, ...]
    arrows: tuple[Arrow, ...]
    groups: tuple[Group, ...]
    errors: tuple[ParseError, ...]
    steps: tuple[Step, ...] = ()  # of a sequence diagram
    spacers: tuple[Arrow, ...] = ()  # `A ~~~ B`: not arrows, they only put B after A
    chart: AnyChart | None = None  # of a chart, which has nothing else
