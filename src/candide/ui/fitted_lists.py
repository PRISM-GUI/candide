"""Trees as tall as their rows, up to a most: a short list under a diagram leaves the diagram its room."""

from __future__ import annotations


def fitted_tree(vb, tree, most: int, **options) -> None:
    try:
        vb.tree(tree, rows="fit", max_rows=most, **options)
    except TypeError:
        # simplify: PRISM 0.1.18 and before have no fitted trees: the tree takes its share of the column, even for a row.
        vb.tree(tree, **options)
