"""What the PRISM at hand can do, by the names it gives (`prism.features`, which only ever grows). PRISM 0.1.19 gives none."""

from __future__ import annotations

import prism


def prism_has(feature: str) -> bool:
    return feature in getattr(prism, "features", frozenset())
