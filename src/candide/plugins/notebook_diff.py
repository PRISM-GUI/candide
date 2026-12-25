"""What changed in a notebook, cell by cell: git compares the JSON it is kept in."""

from __future__ import annotations

from candide.agents.diffs import unified
from candide.core import notebook as nb
from candide.core.notebook_pairs import pairs, said_of_move


def notebook_diff(path: str, old: str | None, new: str | None) -> str | None:
    """As `git diff` writes it; `old` None for a new file. None when either side is no notebook, or is gone."""
    if new is None:
        return None
    try:
        before, after = None if old is None else nb.read(old.encode()), nb.read(new.encode())
    except ValueError:
        return None
    about = _moves(before, after) if before is not None else ({}, {})
    changed = unified(path, before and _as_words(before, about[0]), _as_words(after, about[1]))
    if _beside_the_words(before or nb.empty()) == _beside_the_words(after):
        return changed or ("" if old == new else f"{path}: only how Jupyter writes it changed\n")
    more = "results, or what Jupyter keeps with them, changed too (not shown)" if changed else "only the results, or what Jupyter keeps with them, changed"
    return f"{path}: {more}\n{changed}"


def _moves(before: nb.Notebook, after: nb.Notebook) -> tuple[dict[int, str], dict[int, str]]:
    """What is said of the cells that were moved, by their place before, and by their place after."""
    said = [(pair, said_of_move(before.cells, after.cells, pair)) for pair in pairs(before.cells, after.cells) if pair.moved]
    return {pair.old: gone for pair, (gone, _) in said}, {pair.new: come for pair, (_, come) in said}


def _as_words(book: nb.Notebook, about: dict[int, str]) -> str:
    """`about`: what more is said of some cells, by their place."""
    return "\n".join(f"# %%{_kind(cell)}{about.get(at, '')}\n{nb.source_of(cell).rstrip()}\n" for at, cell in enumerate(book.cells))


def _beside_the_words(book: nb.Notebook) -> list[dict]:
    """Of each cell that has some: results, pictures, tags."""
    kept = [{key: value for key, value in cell.items() if value and key not in ("source", "cell_type", "id")} for cell in book.cells]
    return [each for each in kept if each]


def _kind(cell: dict) -> str:
    return "" if cell["cell_type"] == "code" else f" [{cell['cell_type']}]"
