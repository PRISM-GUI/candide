"""Ranking for the "Go to File" popup."""

import pathlib

LIMIT = 50


def is_subsequence(needle: str, text: str) -> bool:
    remaining = iter(text)
    return all(char in remaining for char in needle)


def _sort_key(query: str, path: str) -> tuple[bool, int, str]:
    name = pathlib.PurePosixPath(path).name.lower()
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
    return sorted(matches, key=lambda path: _sort_key(needle, path))[:limit]
