"""Ranking for the "Go to File" popup."""

import prism

LIMIT = 50


def rank(
    files: list[str], query: str, recent: list[str] = (), limit: int = LIMIT
) -> list[str]:
    """Best matches first; `recent` is most recent first and only orders an empty query."""
    needle = query.replace(" ", "").lower()
    if not needle:
        known = set(files)
        opened = [path for path in recent if path in known]
        rest = sorted(known.difference(opened))
        return (opened + rest)[:limit]
    return [path for path, _ in prism.fuzzy_rank(files, needle, limit)]


_STEPS = {"Up": -1, "Down": 1, "PageUp": -10, "PageDown": 10}


def moved(selected: int | None, key: str, count: int) -> int | None:
    """The row a key in the query field selects among `count` results."""
    if count == 0:
        return None
    step = _STEPS[key]
    start = -1 if selected is None and step > 0 else (selected or 0)
    return min(max(start + step, 0), count - 1)
