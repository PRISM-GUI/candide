"""Who can take a task instead of a new agent: the conversations of the Agents panel, and the agents that already run in
Herdr's terminals."""

from __future__ import annotations

import pathlib
from collections.abc import Iterable

from candide.agents.issue_prompt import Task
from candide.agents.sessions import Running
from candide.core.herdr import Terminal

_GOES_ON = "(goes on)"


def conversations(running: Iterable[tuple[str, Running]], task: Task, place: str, root: pathlib.Path) -> dict[str, int]:
    """By what the popup says. `place` "folder": the task is about what this window shows, which a worktree has not."""
    return {
        f"{label} {_GOES_ON}": each.id
        for label, each in running
        if not each.ended
        and each.session is not None
        and each.root in (None, root)
        and (each.worktree is None or place != "folder")
        and (each.purpose is None or not task.needs_tools)
    }


def terminals(agents: Iterable[Terminal], task: Task, root: pathlib.Path) -> dict[str, Terminal]:
    """Those that work on this project first."""
    if task.needs_tools:
        return {}
    nearest = sorted(agents, key=lambda each: not works_on(each, root))
    return {f"{each.title} in {_folder_name(each)}, Herdr {each.address} {_GOES_ON}": each for each in nearest}


def works_on(terminal: Terminal, root: pathlib.Path) -> bool:
    """On another machine only the folder's name can tell."""
    if terminal.machine:
        return _folder_name(terminal) == root.name
    return bool(terminal.folder) and pathlib.Path(terminal.folder).is_relative_to(root)


def told_elsewhere(prompt: str, terminal: Terminal, root: pathlib.Path) -> str:
    """ "This project" and "here" are the window's: said to an agent that works in another folder."""
    if not terminal.machine and works_on(terminal, root):
        return prompt
    where = f"{root.name}, which is in {root} on another machine" if terminal.machine else f"in {root}"
    return f"This is about the project {where}.\n\n{prompt}"


def _folder_name(terminal: Terminal) -> str:
    return pathlib.PurePath(terminal.folder.replace("\\", "/")).name or terminal.folder or "?"
