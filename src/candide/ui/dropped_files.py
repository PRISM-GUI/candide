"""Files dropped on the window: they open; a picture goes with the agent's prompt, when a conversation shows. Any file
dropped on the prompt itself goes with it."""

from __future__ import annotations

import pathlib

from candide.ui.agent_attachments import PICTURES


def take_dropped(window, paths: list[str]) -> None:
    """The window's logic thread."""
    if window._agents.dropped_on_prompt(paths):
        return
    for path in map(pathlib.Path, paths):
        if path.is_dir():
            window.status.value = f"{path.name} is a folder: File, Open Folder shows it in its own window"
        elif path.suffix.lower() in PICTURES and window._agents.takes_drops:
            window._reveal_panel("agents")
            window._agents.attach([path])
        else:
            window._see(_as_the_project_names_it(window.core.workspace.root, path))


def _as_the_project_names_it(root: pathlib.Path, path: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return str(path)
