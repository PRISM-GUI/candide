"""A file's change as text."""

from __future__ import annotations

import difflib


def unified(path: str, old: str | None, new: str, new_path: str = "") -> str:
    """As `git diff` writes it; `old` None for a new file, `new_path` when it is not the same file."""
    before = f"a/{path}" if old is not None else "/dev/null"
    lines = difflib.unified_diff((old or "").splitlines(keepends=True), new.splitlines(keepends=True), before, f"b/{new_path or path}")
    return "".join(line if line.endswith("\n") else f"{line}\n\\ No newline at end of file\n" for line in lines)
