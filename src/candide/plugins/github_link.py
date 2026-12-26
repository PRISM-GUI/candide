"""The address of a file's lines on GitHub: at a commit GitHub has, so that it says the same lines for ever."""

from __future__ import annotations

import pathlib
import urllib.parse

from candide.core.line_match import steps
from candide.plugins.git import Git
from candide.plugins.github_model import remote_owner


def link_to_lines(git: Git, remotes: dict[str, str], path: str, text: str, lines: tuple[int, int] | None) -> str:
    """Of `lines`, the first and the last from 1, as they are in `text`: the ones that commit has too. ValueError says why there is none."""
    found = next(filter(None, map(lambda name: _at_remote(git, name, path), _in_order(git, remotes))), None)
    if found is None:
        raise ValueError(f"GitHub does not have {path} yet: push it first")
    remote, commit, there = found
    owner, name = remote_owner(remotes[remote])
    address = f"https://github.com/{owner}/{name}/blob/{commit}/{urllib.parse.quote(git.prefix() + path)}"
    if lines is None:
        return address
    first, last = _lines_there(there, text, lines)
    plain = "?plain=1" if pathlib.PurePosixPath(path).suffix.lower() in (".md", ".markdown") else ""  # else a page, without lines
    return f"{address}{plain}#L{first}" + (f"-L{last}" if last > first else "")


def _in_order(git: Git, remotes: dict[str, str]) -> list[str]:
    """Those on GitHub: the branch's own first, then origin."""
    ours = git.tracked_remote()
    return sorted((name for name, url in remotes.items() if remote_owner(url) is not None), key=lambda name: (name != ours, name != "origin"))


def _at_remote(git: Git, remote: str, path: str) -> tuple[str, str, str] | None:
    commit = git.last_pushed(remote)
    there = git.text_at(commit, path) if commit is not None else None
    return None if there is None else (remote, commit, there)


def _lines_there(there: str, text: str, lines: tuple[int, int]) -> tuple[int, int]:
    first, last = lines[0] - 1, lines[1]
    same = [
        old_start + at - start
        for kind, old_start, _old_end, start, end in steps(there.splitlines(), text.splitlines())
        if kind == "equal"
        for at in range(max(start, first), min(end, last))
    ]
    if not same:
        raise ValueError("GitHub does not have these lines yet: push them first")
    return same[0] + 1, same[-1] + 1
