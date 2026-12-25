"""Go to Symbol: the quick-open popup with "@" (this file) or "#" (the whole project)."""

import prism

FILE_PREFIX = "@"
WORKSPACE_PREFIX = "#"


def file_query(query: str) -> str | None:
    return query[len(FILE_PREFIX) :] if query.startswith(FILE_PREFIX) else None


def workspace_query(query: str) -> str | None:
    return query[len(WORKSPACE_PREFIX) :] if query.startswith(WORKSPACE_PREFIX) else None


def symbol_label(symbol, place: bool = False) -> str:
    kind = f"{symbol.kind} in {symbol.container}" if symbol.container else symbol.kind
    label = f"{symbol.name}  {kind}"
    if place:
        label += f"  {symbol.location.path}:{symbol.location.range.start.line + 1}"
    return label


def matching(symbols: list, query: str) -> list:
    """The symbols whose name fuzzy-matches the query, best first; all, in order, for none."""
    needle = query.replace(" ", "")
    return definitions_first([s for s, _ in prism.fuzzy_rank(symbols, needle, key=lambda s: s.name)], needle)


def definitions_first(symbols: list, needle: str) -> list:
    """Those of that very name first; a function's variables, which are many, after what has a name of its own."""
    if not needle:
        return symbols
    return sorted(symbols, key=lambda each: (each.name.lower() != needle.lower(), each.kind == "variable"))
