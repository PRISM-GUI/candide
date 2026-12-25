"""What changed in a notebook, cell by cell: git compares the JSON it is kept in."""

from __future__ import annotations

from candide.agents.diffs import unified
from candide.core import notebook as nb


def notebook_diff(path: str, old: str | None, new: str | None) -> str | None:
    """As `git diff` writes it; `old` None for a new file. None when either side is no notebook, or is gone."""
    if new is None:
        return None
    try:
        before, after = None if old is None else nb.read(old.encode()), nb.read(new.encode())
    except ValueError:
        return None
    changed = unified(path, before and _as_words(before), _as_words(after))
    if _beside_the_words(before or nb.empty()) == _beside_the_words(after):
        return changed or ("" if old == new else f"{path}: only how Jupyter writes it changed\n")
    more = "results, or what Jupyter keeps with them, changed too (not shown)" if changed else "only the results, or what Jupyter keeps with them, changed"
    return f"{path}: {more}\n{changed}"


def _as_words(book: nb.Notebook) -> str:
    return "\n".join(f"# %%{_kind(cell)}\n{nb.source_of(cell).rstrip()}\n" for cell in book.cells)


def _beside_the_words(book: nb.Notebook) -> list[dict]:
    """Of each cell that has some: results, pictures, tags."""
    kept = [{key: value for key, value in cell.items() if value and key not in ("source", "cell_type", "id")} for cell in book.cells]
    return [each for each in kept if each]


def _kind(cell: dict) -> str:
    return "" if cell["cell_type"] == "code" else f" [{cell['cell_type']}]"
