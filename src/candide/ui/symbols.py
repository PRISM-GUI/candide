"""Go to Symbol: the quick-open popup with "@" (this file) or "#" (the whole project)."""

from candide.ui.quick_open import is_subsequence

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
    """The symbols whose name holds the query's letters in order, in their file order."""
    needle = query.replace(" ", "").lower()
    return [symbol for symbol in symbols if is_subsequence(needle, symbol.name.lower())]
