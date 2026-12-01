"""Ranking for the "Go to File" popup."""

import heapq

LIMIT = 50


def is_subsequence(needle: str, text: str) -> bool:
    # str.find in a loop, not `all(c in iter(text))`: about 15 times faster, which typing in a
    # tree of tens of thousands of files feels.
    at = -1
    for char in needle:
        at = text.find(char, at + 1)
        if at < 0:
            return False
    return True


def _sort_key(query: str, path: str) -> tuple[bool, int, str]:
    name = path.rpartition("/")[2].lower()  # not PurePosixPath: one letter can match thousands
    return (not is_subsequence(query, name), len(path), path)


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
    matches = [path for path in files if is_subsequence(needle, path.lower())]
    return heapq.nsmallest(limit, matches, key=lambda path: _sort_key(needle, path))


_STEPS = {"Up": -1, "Down": 1, "PageUp": -10, "PageDown": 10}


def moved(selected: int | None, key: str, count: int) -> int | None:
    """The row a key in the query field selects among `count` results."""
    if count == 0:
        return None
    step = _STEPS[key]
    start = -1 if selected is None and step > 0 else (selected or 0)
    return min(max(start + step, 0), count - 1)
