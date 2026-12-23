"""Ranking for the "Go to File" popup."""

import itertools

import prism

LIMIT = 50


def displayable(text: str) -> str:
    """A file name from os.walk may hold lone surrogates (a non-UTF-8 name): show them as U+FFFD."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _name(path: str) -> str:
    return path.rpartition("/")[2]


def _hidden(path: str) -> bool:
    return any(part.startswith(".") for part in path.split("/"))


def _ranked(files: list[str], needle: str, limit: int, key=None) -> list[str]:
    return [path for path, _ in prism.fuzzy_rank(files, needle, limit=limit, key=key)]


def rank(
    files: list[str], query: str, recent: list[str] = (), limit: int = LIMIT
) -> list[str]:
    """Best matches first; `recent` is most recent first and only orders an empty query, where
    what is in a hidden folder comes last."""
    needle = query.replace(" ", "").lower()
    if not needle:
        known = set(files)
        opened = [path for path in recent if path in known]
        rest = sorted(known.difference(opened), key=lambda path: (_hidden(path), path))
        return (opened + rest)[:limit]
    by_length = sorted(files, key=lambda path: (len(path), path))
    named = _ranked(by_length, needle, limit, key=_name)
    if len(named) >= limit:
        return named
    rest = _ranked(sorted(set(files).difference(named)), needle, limit - len(named))
    return named + rest


_STEPS = {"Up": -1, "Down": 1, "PageUp": -10, "PageDown": 10}


def moved(selected: int | None, key: str, count: int) -> int | None:
    """The row a key in the query field selects among `count` results."""
    if count == 0:
        return None
    step = _STEPS[key]
    start = -1 if selected is None and step > 0 else (selected or 0)
    return min(max(start + step, 0), count - 1)


def distinct(labels: list[str]) -> list[str]:
    """`labels` with a number added to those already said: each row of a list names one thing."""
    told: dict[str, None] = {}
    for label in labels:
        names = itertools.chain([label], (f"{label} ({n})" for n in itertools.count(2)))
        told[next(name for name in names if name not in told)] = None
    return list(told)
