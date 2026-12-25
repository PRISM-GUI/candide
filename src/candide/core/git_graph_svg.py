"""A Mermaid gitGraph drawn as an SVG: a column a branch and a row a commit, the first at the top, or at the bottom when BT is
asked; a row a branch when LR is, if its commits have room."""

from __future__ import annotations

import math

from candide.core.mermaid.model import Commit, GitGraph
from candide.core.svg_marks import (
    MARGIN, TEXT, WIDTH, Look, draw_box, draw_diamond, draw_dot, draw_legend, draw_line, draw_text, draw_title, shortened, svg_page, widest,
)
from candide.core.svg_text import text_width

_ROW, _LOWEST, _TALLEST = 30.0, 16.0, 3000.0
_LANE = 26.0
_MOST_ACROSS, _WIDEST_STEP, _WIDEST_NAME = 30, 90.0, 150.0  # drawn from left to right
_SLANTED, _TURN = 150.0, 40.0  # the longest name written aslant, and its angle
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
    if graph.direction == "LR" and len(graph.commits) <= _MOST_ACROSS:
        return _across(graph, colours, top, title, look)
    top, legend = draw_legend([(branch, colour, 10) for branch, colour in colours.items()], top, look)
    row = max(_LOWEST, min(_ROW, _TALLEST / len(graph.commits)))
    rows = range(len(graph.commits))[:: -1 if graph.direction == "BT" else 1]
    places = [(MARGIN + 10 + _LANE * graph.branches.index(c.branch), top + 6 + row * (at + 0.5)) for at, c in zip(rows, graph.commits)]
    left = MARGIN + 10 + _LANE * len(graph.branches)
    texts = [_text(graph, c, left, y, look) for c, (_x, y) in zip(graph.commits, places)]
    parts = [title, legend, *_links(graph, places, colours, row), *_marks(graph, places, colours, look), *texts]
    return svg_page(top + 6 + row * len(graph.commits) + MARGIN, parts, look)


def _across(graph: GitGraph, colours: dict[str, str], top: float, title: str, look: Look) -> str:
    left = MARGIN + widest(graph.branches, _WIDEST_NAME) + 24
    step = min((WIDTH - MARGIN - left) / len(graph.commits), _WIDEST_STEP)
    places = [(left + step * (at + 0.5), top + _LANE * (graph.branches.index(c.branch) + 0.5)) for at, c in enumerate(graph.commits)]
    bottom = top + _LANE * len(graph.branches) + 12
    names = [
        draw_text(shortened(branch, _WIDEST_NAME), MARGIN, top + _LANE * (at + 0.5), colour, bold=True) for at, (branch, colour) in enumerate(colours.items())
    ]
    guides = [draw_line([(x, y), (x, bottom)], look.grid, 1) for x, y in places]
    said = [shortened(_said(graph, commit), _SLANTED) for commit in graph.commits]
    texts = [draw_text(text, x + 4, bottom + 4, look.ink, anchor="end", turn=-_TURN) for text, (x, _y) in zip(said, places)]
    parts = [title, *guides, *names, *_links(graph, places, colours, step, True), *_marks(graph, places, colours, look), *texts]
    return svg_page(bottom + widest(said, _SLANTED) * math.sin(math.radians(_TURN)) + 2 * MARGIN, parts, look)


def _said(graph: GitGraph, commit: Commit) -> str:
    """In the few words there is room for: its name, else what it does, and its tags."""
    return " ".join([commit.id or _what(graph, commit), *(f"[{tag}]" for tag in commit.tags)])


def _links(graph: GitGraph, places: list[tuple[float, float]], colours: dict[str, str], step: float, across: bool = False) -> list[str]:
    ends = [(at, parent, colours[_owner(graph, c, parent)]) for at, c in enumerate(graph.commits) for parent in c.parents]
    if not across:
        return [_link(places[parent], places[at], colour, step) for at, parent, colour in ends]
    turned = [(y, x) for x, y in places]
    return [_link(turned[parent], turned[at], colour, step, turned=True) for at, parent, colour in ends]


def _marks(graph: GitGraph, places: list[tuple[float, float]], colours: dict[str, str], look: Look) -> list[str]:
    return [_mark(c, *place, colours[c.branch], look) for c, place in zip(graph.commits, places)]


def _owner(graph: GitGraph, commit: Commit, parent: int) -> str:
    """The branch a link is of: the one merged, or the one that starts."""
    return graph.commits[parent].branch if commit.kind == "merge" and parent == commit.parents[-1] else commit.branch


def _link(parent: tuple[float, float], child: tuple[float, float], colour: str, row: float, turned: bool = False) -> str:
    """Along the lane further to the right, and across beside the end that lies in the other lane. `turned`: x is y."""
    (x1, y1), (x2, y2) = parent, child
    half = row / 2 if y2 > y1 else -row / 2
    bend = [(x2, y1 + half)] if x2 > x1 else [(x1, y2 - half)] if x2 < x1 else []
    points = [parent, *bend, child]
    return draw_line([(y, x) for x, y in points] if turned else points, colour, 2)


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
