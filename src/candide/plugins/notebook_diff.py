"""What changed in a notebook, cell by cell: git compares the JSON it is kept in."""

from __future__ import annotations

from candide.agents.diffs import unified
from candide.core import notebook as nb


def notebook_diff(path: str, old: str | None, new: str | None) -> str | None:
    """As `git diff` writes it; `old` None for a new file. None when either side is no notebook, or is gone."""
    if new is None:
        return None
    try:
        before, after = None if old is None else _as_words(old), _as_words(new)
    except ValueError:
        return None
    changed = unified(path, before, after)
    return changed or ("" if old == new else f"{path}: only the results, or what Jupyter keeps with them, changed\n")


def _as_words(notebook: str) -> str:
    return "\n".join(f"# %%{_kind(cell)}\n{nb.source_of(cell).rstrip()}\n" for cell in nb.read(notebook.encode()).cells)


def _kind(cell: dict) -> str:
    return "" if cell["cell_type"] == "code" else f" [{cell['cell_type']}]"
