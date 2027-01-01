"""Trees as tall as their rows, up to a most: a short list under a diagram leaves the diagram its room."""

from __future__ import annotations


def fitted_tree(vb, tree, most: int, **options) -> None:
    vb.tree(tree, rows="fit", max_rows=most, **options)
