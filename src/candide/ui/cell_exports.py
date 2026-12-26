"""The script in front as a notebook, and the notebook in front as a script: a new file beside it, never one that is there."""

from __future__ import annotations

import concurrent.futures
import pathlib
from collections.abc import Callable

from candide.core import notebook as nb
from candide.core.project_changes import is_ours
from candide.core.script_notebook import as_notebook, as_script

_MOST_NAMES = 99


def save_script(window) -> None:
    """With the results of the cells that did not change since they ran."""
    script = window._scripts.shown()
    if script is None or not script.pieces:
        return
    ran = {at: run for at, run in script.runs.items() if run.piece.is_code}
    same = {at: run.cell for at, run in ran.items() if run.piece.text == script.pieces[at].text and not script.session.waits(run.cell)}
    left = len(ran) - len(same)
    book = as_notebook(script.pieces, {at: dict(cell) for at, cell in same.items()})
    _save(window, script.path, ".ipynb", lambda: nb.write(book), f": {left} changed since they ran, their results are left out" if left else "")


def save_notebook(window) -> None:
    path = window.current_file.value
    book = window._notebooks.frozen(path)
    if book is None:
        return
    if book.language != "python":
        window.status.value = f"{path} is not in Python"
        return
    _save(window, path, ".py", lambda: as_script(book).encode(), ", without its results")


def _save(window, path: str, suffix: str, made: Callable[[], bytes], more: str) -> None:
    def done(saved: concurrent.futures.Future) -> None:
        if (error := saved.exception()) is not None:
            window.status.value = f"Could not write it: {getattr(error, 'strerror', None) or error}"
            return
        window._open_saying(saved.result(), f"Made {saved.result()}{more}")

    root = window.core.workspace.root
    window._runner.submit(lambda: _write_new(root, path, suffix, made())).add_done_callback(lambda saved: window._post(lambda: done(saved)))


def _write_new(root: pathlib.Path, path: str, suffix: str, data: bytes) -> str:
    """Under the first free name: a.ipynb, a_2.ipynb..."""
    stem = path.rsplit(".", 1)[0]
    for name in (f"{stem}{suffix}", *(f"{stem}_{number}{suffix}" for number in range(2, _MOST_NAMES))):
        if not is_ours(root, name):
            raise OSError(f"{name} is not a place in the project")
        try:
            with (root / name).open("xb") as file:
                file.write(data)
            return name
        except FileExistsError:
            continue
    raise OSError(f"{stem}{suffix} and {_MOST_NAMES - 1} others are there")
