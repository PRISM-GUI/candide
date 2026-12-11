"""A pure function giving one folder's view of what uses what."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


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
