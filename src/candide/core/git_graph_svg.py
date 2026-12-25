"""A Mermaid gitGraph drawn as an SVG: a column a branch, a row a commit, the first at the top, whichever way was asked."""

from __future__ import annotations

from candide.core.mermaid.model import Commit, GitGraph
from candide.core.svg_marks import MARGIN, TEXT, WIDTH, Look, draw_box, draw_diamond, draw_dot, draw_legend, draw_line, draw_text, draw_title, shortened, svg_page
from candide.core.svg_text import text_width

_ROW, _LOWEST, _TALLEST = 30.0, 16.0, 3000.0
_LANE = 26.0
_SAID = {"commit": "", "highlight": "highlighted", "reverse": "reverted", "merge": "merge", "cherry-pick": "cherry-picked"}


def summary(graph: GitGraph) -> str:
    return f"Git graph of {count(graph)} commits on {len(graph.branches)} branches"


def count(graph: GitGraph) -> int:
    return len(graph.commits)


def table(graph: GitGraph) -> list[list[str]]:
    return [["", "Branch", "What", "Tags"], *(_row(graph, at, c) for at, c in enumerate(graph.commits, 1))]


def _row(graph: GitGraph, at: int, commit: Commit) -> list[str]:
    return [commit.id or f"commit {at}", commit.branch, _what(graph, commit), ", ".join(commit.tags)]


def _what(graph: GitGraph, commit: Commit) -> str:
    merged = f" of {graph.commits[commit.parents[-1]].branch}" if commit.kind == "merge" else ""
    return ": ".join(filter(None, [_SAID[commit.kind] + merged, commit.message]))


def drawn(graph: GitGraph, look: Look) -> str:
    top, title = draw_title(graph.title, look)
    colours = {branch: look.colours[at % len(look.colours)] for at, branch in enumerate(graph.branches)}
    top, legend = draw_legend([(branch, colour, 10) for branch, colour in colours.items()], top, look)
    row = max(_LOWEST, min(_ROW, _TALLEST / len(graph.commits)))
    places = [(MARGIN + 10 + _LANE * graph.branches.index(c.branch), top + 6 + row * (at + 0.5)) for at, c in enumerate(graph.commits)]
    left = MARGIN + 10 + _LANE * len(graph.branches)
    links = [_link(places[parent], places[at], colours[_owner(graph, c, parent)], row) for at, c in enumerate(graph.commits) for parent in c.parents]
    marks = [_mark(c, *place, colours[c.branch], look) for c, place in zip(graph.commits, places)]
    texts = [_text(graph, c, left, y, look) for c, (_x, y) in zip(graph.commits, places)]
    return svg_page(top + 6 + row * len(graph.commits) + MARGIN, [title, legend, *links, *marks, *texts], look)


def _owner(graph: GitGraph, commit: Commit, parent: int) -> str:
    """The branch a link is of: the one merged, or the one that starts."""
    return graph.commits[parent].branch if commit.kind == "merge" and parent == commit.parents[-1] else commit.branch


def _link(parent: tuple[float, float], child: tuple[float, float], colour: str, row: float) -> str:
    """Down the lane further to the right, and across beside the end that lies in the other lane."""
    (x1, y1), (x2, y2) = parent, child
    bend = [(x2, y1 + row / 2)] if x2 > x1 else [(x1, y2 - row / 2)] if x2 < x1 else []
    return draw_line([parent, *bend, child], colour, 2)


def _mark(commit: Commit, x: float, y: float, colour: str, look: Look) -> str:
    if commit.kind == "highlight":
        return draw_box(x - 7, y - 7, 14, 14, colour, 2, edge=look.ink)
    if commit.kind == "reverse":
        cross = [draw_line([(x - 4, y - 4 * way), (x + 4, y + 4 * way)], look.background, 2) for way in (1, -1)]
        return draw_dot(x, y, 7, colour, look.background) + "".join(cross)
    if commit.kind == "cherry-pick":
        return draw_diamond(x, y, 8, colour, look.background)
    return draw_dot(x, y, 6, look.background, colour) if commit.kind == "merge" else draw_dot(x, y, 6, colour, look.background)


def _text(graph: GitGraph, commit: Commit, x: float, y: float, look: Look) -> str:
    name = shortened(commit.id, (WIDTH - x) / 3)
    parts = [draw_text(name, x, y, look.ink)] if name else []
    x += text_width(name, TEXT) + 12 if name else 0
    for tag in commit.tags:
        said = shortened(tag, 150)
        width = text_width(said, TEXT) + 12
        if x + width > WIDTH - MARGIN:
            break
        parts += [draw_box(x, y - 8, width, 16, look.grid, 8), draw_text(said, x + 6, y, look.ink)]
        x += width + 8
    said = shortened(_what(graph, commit), max(WIDTH - MARGIN - x, 0)) if x < WIDTH - 3 * MARGIN else ""
    return "".join([*parts, draw_text(said, x, y, look.soft) if said else ""])
