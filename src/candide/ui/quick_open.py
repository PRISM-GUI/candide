"""Ranking for the "Go to File" popup."""

import prism

LIMIT = 50


def _name(path: str) -> str:
    return path.rpartition("/")[2]


def _ranked(files: list[str], needle: str, key=None) -> list[str]:
    return [path for path, _ in prism.fuzzy_rank(files, needle, key=key)]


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
    by_length = sorted(files, key=lambda path: (len(path), path))
    named = _ranked(by_length, needle, key=_name)
    rest = _ranked(sorted(set(files).difference(named)), needle)
    return (named + rest)[:limit]


_STEPS = {"Up": -1, "Down": 1, "PageUp": -10, "PageDown": 10}


def moved(selected: int | None, key: str, count: int) -> int | None:
    """The row a key in the query field selects among `count` results."""
    if count == 0:
        return None
    step = _STEPS[key]
    start = -1 if selected is None and step > 0 else (selected or 0)
    return min(max(start + step, 0), count - 1)
