"""A pure function giving one folder's view of what uses what."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

_BESIDE = frozenset({"tests", "test", "doc", "docs", "examples", "benchmarks", "scripts", "tools", "setup.py", "conftest.py", "noxfile.py"})


@dataclass(frozen=True)
class Node:
    path: str  # workspace-relative; "" for the root
    kind: str  # "folder" | "file" | "outside" | "more"
    files: int  # files under it (1 for a file)
    folded: tuple[str, ...] = ()  # for a "more" node: the child paths it folds


@dataclass(frozen=True)
class FolderView:
    folder: str
    nodes: tuple[Node, ...]
    links: tuple[tuple[int, int, int], ...]  # (from node, to node, weight)


def normalize_folder(folder: str) -> str:
    """The same folder no matter how it was typed: `./src`, `src/` and `src\\a` all normalise."""
    folder = folder.replace("\\", "/")
    if folder.startswith("./"):
        folder = folder[2:]
    folder = folder.strip("/")
    return "" if folder == "." else folder


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _ancestor_counts(files: Iterable[str]) -> dict[str, int]:
    """In one pass: for every path, how many files are it or under it."""
    counts: dict[str, int] = {}
    for f in files:
        path = f
        while path:
            counts[path] = counts.get(path, 0) + 1
            path = _parent(path)
    return counts


def _map_end(end: str, folder: str, prefix: str) -> str:
    if end.startswith(prefix):
        return prefix + end[len(prefix) :].split("/")[0]
    parts, fparts = end.split("/"), folder.split("/")
    i = 0
    while i < len(parts) and i < len(fparts) and parts[i] == fparts[i]:
        i += 1
    return "/".join(parts[: i + 1])


def folder_view(
    uses: Iterable[tuple[str, str]], files: Iterable[str], folder: str, cap: int = 24
) -> FolderView:
    files = list(files)
    file_set = set(files)
    prefix = folder + "/" if folder else ""
    counts = _ancestor_counts(files)

    children = {prefix + f[len(prefix) :].split("/")[0] for f in files if f.startswith(prefix)}

    weights: dict[tuple[str, str], int] = {}
    for src, dst in uses:
        if not src.startswith(prefix) and not dst.startswith(prefix):
            continue
        s, d = _map_end(src, folder, prefix), _map_end(dst, folder, prefix)
        if s == d:
            continue
        if any(p.startswith(prefix) and not counts.get(p) for p in (s, d)):
            continue  # one end is a file that no longer exists
        weights[(s, d)] = weights.get((s, d), 0) + 1

    children |= {p for pair in weights for p in pair if p.startswith(prefix)}

    weight = {c: 0 for c in children}
    for (a, b), w in weights.items():
        for c in (a, b):
            if c in weight:
                weight[c] += w

    folded: set[str] = set()
    more: str | None = None
    if len(children) > cap:
        folded = set(sorted(children, key=lambda c: (-weight[c], c))[cap:])
        more = folder
        summed: dict[tuple[str, str], int] = {}
        for (a, b), w in weights.items():
            a2 = more if a in folded else a
            b2 = more if b in folded else b
            if a2 != b2:
                summed[(a2, b2)] = summed.get((a2, b2), 0) + w
        weights = summed

    kept = children - folded
    outside = sorted({p for pair in weights for p in pair if p not in kept and p != more})
    ordered = sorted(kept, key=lambda p: (p in file_set, p)) + outside
    if more is not None:
        ordered.append(more)

    def node(path: str) -> Node:
        if path == more:
            return Node(path, "more", sum(counts.get(c, 0) for c in folded), tuple(sorted(folded)))
        kind = "outside" if path not in kept else ("file" if path in file_set else "folder")
        return Node(path, kind, counts.get(path, 0))

    nodes = tuple(node(p) for p in ordered)
    index = {p: i for i, p in enumerate(ordered)}
    links = tuple(sorted((index[a], index[b], w) for (a, b), w in weights.items()))
    return FolderView(folder, nodes, links)


def way_in(view: FolderView) -> str | None:
    """The folder that holds the code, when this one holds nothing else but what goes with it: its tests, a `setup.py`."""
    inside = [node for node in view.nodes if node.kind != "outside" and node.path.rpartition("/")[2] not in _BESIDE]
    return inside[0].path if len(inside) == 1 and inside[0].kind == "folder" else None


def without_outside(view: FolderView) -> FolderView:
    """Only what the folder holds."""
    kept = [index for index, node in enumerate(view.nodes) if node.kind != "outside"]
    new = {index: position for position, index in enumerate(kept)}
    links = tuple((new[a], new[b], weight) for a, b, weight in view.links if a in new and b in new)
    return FolderView(view.folder, tuple(view.nodes[index] for index in kept), links)


def dependency_order(count: int, links: Iterable[tuple[int, int, int]]) -> list[int]:
    """The nodes 0 to `count` - 1, what uses the others first. A link that then goes back closes a circle; those
    that go back are light ones: Eades, Lin and Smyth's heuristic, within each group of nodes that reach each other
    (https://doi.org/10.1016/0020-0190(93)90079-O)."""
    uses: list[dict[int, int]] = [{} for _ in range(count)]
    for source, target, weight in links:
        if source != target:
            uses[source][target] = uses[source].get(target, 0) + weight
    reached = [_reached(uses, node) for node in range(count)]
    groups: dict[int, list[int]] = {}
    for node in range(count):
        groups.setdefault(min(other for other in reached[node] if node in reached[other]), []).append(node)
    # A group reaches all that those it uses reach, and itself.
    in_order = sorted(groups.values(), key=lambda group: (-len(reached[group[0]]), group[0]))
    return [node for group in in_order for node in _unwound(uses, group)]


def _reached(uses: list[dict[int, int]], start: int) -> set[int]:
    """`start` and all it uses, near or far."""
    seen, waiting = {start}, [start]
    while waiting:
        new = uses[waiting.pop()].keys() - seen
        seen |= new
        waiting += new
    return seen


def _unwound(uses: list[dict[int, int]], group: list[int]) -> list[int]:
    left, first, last = list(group), [], []

    def out(node: int) -> int:
        return sum(weight for other, weight in uses[node].items() if other in left)

    def into(node: int) -> int:
        return sum(uses[other].get(node, 0) for other in left)

    while left:
        if ends := [node for node in left if not out(node)]:
            last.insert(0, ends[-1])
            left.remove(ends[-1])
            continue
        starts = [node for node in left if not into(node)]
        chosen = starts[0] if starts else max(left, key=lambda node: (out(node) - into(node), -node))
        first.append(chosen)
        left.remove(chosen)
    return first + last
