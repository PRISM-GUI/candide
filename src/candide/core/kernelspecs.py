"""The Jupyter kernels installed on this machine (R, Julia, another Python...), read as data from Jupyter's folders:
nothing of them runs here. https://jupyter-client.readthedocs.io/en/stable/kernels.html#kernel-specs"""

from __future__ import annotations

import json
import os
import pathlib
import re
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field

from candide.core.files import read_regular

_MOST_BYTES = 200_000
_MOST_KERNELS = 100
_NAME = re.compile(r"[\w.-]+", re.ASCII)
_PROJECTS_OWN = ["-m", "ipykernel_launcher"]  # after "python": the kernel of whatever Python runs the notebook


@dataclass(frozen=True)
class Kernelspec:
    name: str
    title: str
    language: str
    command: tuple[str, ...]
    folder: str
    environment: Mapping[str, str] = field(default_factory=dict)
    interrupt: str = "signal"
    in_project: bool = False  # it, or the program it runs: only the user starts it

    def described(self) -> str:
        """For the notebook helper, which starts it."""
        return json.dumps({
            "argv": self.command, "display_name": self.title, "language": self.language, "env": dict(self.environment),
            "interrupt_mode": self.interrupt, "resource_dir": self.folder,
        })


def folders(python: pathlib.Path, environment: Mapping[str, str] = os.environ, platform: str = sys.platform) -> list[pathlib.Path]:
    """Where Jupyter looks, first the user's own, then those of `python`'s environment, then the machine's."""
    named = [environment.get("JUPYTER_DATA_DIR", ""), *environment.get("JUPYTER_PATH", "").split(os.pathsep)]
    prefix = str(python.parent if platform == "win32" else python.parent.parent)
    data = [*named, _users(environment, platform), os.path.join(prefix, "share", "jupyter"), *_machines(environment, platform)]
    return [pathlib.Path(folder) / "kernels" for folder in dict.fromkeys(data) if os.path.isabs(folder)]


def _users(environment: Mapping[str, str], platform: str) -> str:
    home = environment.get("HOME") or os.path.expanduser("~")
    if platform == "darwin":
        return os.path.join(home, "Library", "Jupyter")
    if platform == "win32":
        return os.path.join(environment.get("APPDATA", ""), "jupyter")
    return os.path.join(environment.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "jupyter")


def _machines(environment: Mapping[str, str], platform: str) -> list[str]:
    if platform == "win32":
        return [os.path.join(environment.get("PROGRAMDATA", ""), "jupyter")]
    return ["/usr/local/share/jupyter", "/usr/share/jupyter"]


def installed(places: Iterable[pathlib.Path], project: pathlib.Path) -> list[Kernelspec]:
    """By title. Of two with one name, the first; not the one that is the project's own Python under another name."""
    found: dict[str, Kernelspec] = {}
    for folder in _folders_in(places):
        spec = _read(folder, project.resolve())
        if spec is not None and len(found) < _MOST_KERNELS:
            found.setdefault(spec.name, spec)
    return sorted((spec for spec in found.values() if not _is_projects_python(spec)), key=lambda spec: spec.title.lower())


def _folders_in(places: Iterable[pathlib.Path]) -> Iterator[pathlib.Path]:
    for place in places:
        try:
            yield from sorted(place.iterdir())
        except OSError:
            continue


def _read(folder: pathlib.Path, project: pathlib.Path) -> Kernelspec | None:
    try:
        told = json.loads(read_regular(folder / "kernel.json", _MOST_BYTES, allow_symlink=True))
        real = (folder / "kernel.json").resolve()
    except (OSError, ValueError, RecursionError):
        return None
    if not _NAME.fullmatch(folder.name) or not isinstance(told, dict):
        return None
    command, environment = told.get("argv"), told.get("env") or {}
    if not _are_words(command) or not any("{connection_file}" in word for word in command):
        return None
    if not isinstance(environment, dict) or not _are_words(list(environment.values())):
        return None
    return Kernelspec(
        folder.name.lower(),
        " ".join(_word(told.get("display_name")).split())[:60] or folder.name,
        _word(told.get("language")).lower()[:40],
        tuple(command),
        str(folder),
        environment,
        "message" if told.get("interrupt_mode") == "message" else "signal",
        real.is_relative_to(project) or folder.absolute().is_relative_to(project) or any(_leads_in(word, project) for word in command),
    )


def _leads_in(word: str, project: pathlib.Path) -> bool:
    """Whether it is a path in the project: one that is not absolute goes from the notebook's folder."""
    if not (os.path.isabs(word) or pathlib.PurePath(word).root):  # `/usr/bin/R` goes from no notebook's folder, even on Windows
        return word.startswith(".") or (("/" in word or os.sep in word) and "{" not in word)
    return pathlib.Path(word).resolve().is_relative_to(project) or pathlib.Path(os.path.normpath(word)).is_relative_to(project)


def _are_words(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(word, str) and "\0" not in word for word in value)


def _word(value: object) -> str:
    return value if isinstance(value, str) else ""


def _is_projects_python(spec: Kernelspec) -> bool:
    return re.fullmatch(r"python[\d.]*", spec.command[0]) is not None and list(spec.command[1:3]) == _PROJECTS_OWN


def fitting(kernels: Iterable[Kernelspec], name: str, language: str) -> Kernelspec | None:
    """The one a notebook asks for by its name; else, for another language than Python, one of that language. Never one of the
    project's: whoever wrote the notebook may have written it too. None: the project's Python, or nothing."""
    others = [spec for spec in kernels if not spec.in_project and spec.language == language]
    named = next((spec for spec in others if spec.name == name.lower()), None)
    return named or (others[0] if others and language != "python" else None)
