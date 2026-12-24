"""Files dropped on the window: they open; a picture goes to the agent's prompt, when a conversation shows."""

from __future__ import annotations

import pathlib

from candide.core.files import read_regular

_MOST_BYTES = 20_000_000  # of a picture
_PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


def take_dropped(window, paths: list[str]) -> None:
    """The window's logic thread."""
    for path in map(pathlib.Path, paths):
        mime = _PICTURES.get(path.suffix.lower())
        if path.is_dir():
            window.status.value = f"{path.name} is a folder: File, Open Folder shows it in its own window"
        elif mime is not None and window._agents.takes_drops:
            _to_the_prompt(window, path, mime)
        else:
            window._open(_as_the_project_names_it(window.core.workspace.root, path))


def _to_the_prompt(window, path: pathlib.Path, mime: str) -> None:
    try:
        data = read_regular(path, _MOST_BYTES, allow_symlink=True)
    except OSError as error:
        window.status.value = f"{path.name}: {error.strerror or error}"
        return
    window._reveal_panel("agents")
    window._agents.add_picture(mime, data)


def _as_the_project_names_it(root: pathlib.Path, path: pathlib.Path) -> str:
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return str(path)
