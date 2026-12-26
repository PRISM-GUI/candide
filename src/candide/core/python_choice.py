"""Which Python environment a project uses, when the user picked one: another in its folder, conda's, or one that
several projects share. Kept in the user's settings, never in the project, which could name a program of its own."""

from __future__ import annotations

import json
import os
import pathlib
from collections.abc import Iterable, Mapping

from candide.core.files import read_regular, write_atomic
from candide.core.trust import user_settings

_FILE = "python-environments.json"
_MOST_BYTES = 1_000_000
_PYTHONS = ("bin/python", "Scripts/python.exe", "python.exe")  # the last is conda's on Windows


def python_in(folder: pathlib.Path) -> pathlib.Path | None:
    return next((python for name in _PYTHONS if (python := folder / name).is_file()), None)


def folder_of(python: pathlib.Path) -> pathlib.Path:
    """The environment `python` is in."""
    return python.parent.parent if python.parent.name in ("bin", "Scripts") else python.parent


def is_environment(folder: pathlib.Path) -> bool:
    return is_conda(folder) or (folder / "pyvenv.cfg").is_file()


def is_conda(folder: pathlib.Path) -> bool:
    return (folder / "conda-meta").is_dir()


def activated(python: pathlib.Path, inherited: Mapping[str, str]) -> dict[str, str]:
    """What activating `python`'s environment sets; nothing when it is in none."""
    folder = folder_of(python)
    if not is_environment(folder):
        return {}
    path = os.pathsep.join([str(python.parent), *filter(None, [inherited.get("PATH")])])
    return {"CONDA_PREFIX" if is_conda(folder) else "VIRTUAL_ENV": str(folder), "PATH": path}


def chosen(root: pathlib.Path) -> pathlib.Path | None:
    """The folder of the environment picked for this project; None when none was, or it is gone."""
    said = _read().get(str(root))
    folder = pathlib.Path(said) if said else None
    return folder if folder is not None and python_in(folder) else None


def choose(root: pathlib.Path, folder: pathlib.Path | None) -> None:
    """None: Candide finds it, as without a choice. ValueError for a folder that is no environment."""
    kept = {project: where for project, where in _read().items() if project != str(root)}
    if folder is not None:
        if not (is_environment(folder) and python_in(folder)):
            raise ValueError(f"{folder} is not a Python environment")
        kept[str(root)] = str(folder)
    file = user_settings() / _FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(file, json.dumps(kept, indent=1, sort_keys=True))


def candidates(root: pathlib.Path, below: pathlib.Path) -> list[pathlib.Path]:
    """The environments there are to pick from: the project's first, then the user's, conda's among them. `below`: where its
    Python project is."""
    picked = chosen(root)
    found = [*_in(root), *_in(below), *([picked] if picked else []), *_shared()]
    return [folder for folder in dict.fromkeys(found) if python_in(folder)]


def _shared() -> list[pathlib.Path]:
    home = pathlib.Path.home()
    places = [home / ".virtualenvs", *(pathlib.Path(place) for place in [os.environ.get("WORKON_HOME")] if place)]
    return [*(folder for place in places for folder in _in(place)), *_conda(home / ".conda" / "environments.txt")]


def _in(place: pathlib.Path) -> list[pathlib.Path]:
    try:
        return sorted(folder for folder in place.iterdir() if is_environment(folder))
    except OSError:
        return []


def _conda(listed: pathlib.Path) -> Iterable[pathlib.Path]:
    """Conda writes there every environment it makes."""
    try:
        lines = read_regular(listed, _MOST_BYTES, allow_symlink=True).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [folder for line in lines if line.strip() and is_conda(folder := pathlib.Path(line.strip()))]


def _read() -> dict[str, str]:
    try:
        said = json.loads((user_settings() / _FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(project): str(where) for project, where in said.items()} if isinstance(said, dict) else {}
