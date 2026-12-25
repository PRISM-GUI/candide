"""Git's refusals in the pane's words, on one line: its own last line is often only "Aborting". Pure."""

from __future__ import annotations

CONFLICTS = "There are conflicts: they are in the Changes tab"
IN_THE_WAY = "Commit your changes, discard them or set them aside first"
_MOST_FILES = 3

# What git says, and what is said instead; the first that is found.
_SAID = (
    (("CONFLICT",), CONFLICTS),
    (("is now empty", "nothing to commit, working tree clean"), "Nothing is left of this commit: Skip goes on without it"),
    (("You have unstaged changes", "index contains uncommitted changes", "local changes would be overwritten by"), IN_THE_WAY),
    (("have not concluded", "already a rebase-", "middle of a", "needs merge", "unmerged files", "is already in progress"),
     "Something is under way: finish it or abort it in the Changes tab first"),
    (("[rejected]", "[remote rejected]"), "The server has commits that are not here: pull first"),
    (("There is no tracking information",), "This branch is not on a server yet: push it first"),
)  # fmt: skip


def plain(output: str) -> str:
    """`output` itself when there is nothing better to say."""
    if files := _overwritten(output):
        more = f" and {len(files) - _MOST_FILES} more" if len(files) > _MOST_FILES else ""
        return f"{IN_THE_WAY}: {', '.join(files[:_MOST_FILES])}{more}"
    return next((said for marks, said in _SAID if any(mark in output for mark in marks)), output)


def _overwritten(output: str) -> list[str]:
    lines = output.splitlines()
    if not any("would be overwritten" in line for line in lines):
        return []
    return [line.strip() for line in lines if line.startswith("\t")]
