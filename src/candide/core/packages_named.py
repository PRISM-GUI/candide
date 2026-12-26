"""The package to install for a module that a project's tests did not find. The name of a module does not tell: one of that name
may be anybody's. So it is only one that the project names itself: in an extra, a group, a requirements file, or the
`pip install` lines of its CI. And none that it takes from elsewhere than PyPI, where the same name may be anybody's."""

from __future__ import annotations

import itertools
import pathlib
import re
import shlex
from collections.abc import Container, Iterable, Iterator
from typing import NamedTuple

from candide.core.files import read_regular
from candide.core.python_env import PythonProject, pyproject_of
from candide.core.python_packages import canonical, name_in, needs_named, requirement

_NOT_FOUND = re.compile(r"No module named '([^'\n]{1,200})'")
_INSTALLS = re.compile(r"\bpip3?[ \t]+install[ \t]+(?P<words>[^\n]{1,4000})")
_ENDS = re.compile(r"\s(?:&&|\|\|?|;|#)\s|;\s")  # what follows is another command
_WITH_A_FILE = ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-t", "--target")
_ANOTHER_INDEX = re.compile(r"(?<!\S)[\"']?(?:-[if]|--(?:extra-)?index|--default-index|--find-links|--no-index)")
_SET_ANOTHER = re.compile(r"\b(?:PIP|UV)_\w*(?:INDEX|FIND_LINKS)|\bpip3?[ \t]+config\b")  # for every command of the file
_CI = (".github/workflows/*.yml", ".github/workflows/*.yaml", ".gitlab-ci.yml")
_MOST_FILES, _MOST_BYTES = 50, 500_000
_CALLED = {  # those whose package has another name
    "attr": "attrs", "bs4": "beautifulsoup4", "cv2": "opencv-python", "dateutil": "python-dateutil", "docx": "python-docx", "dotenv": "python-dotenv",
    "fitz": "pymupdf", "git": "gitpython", "jose": "python-jose", "jwt": "pyjwt", "magic": "python-magic", "OpenSSL": "pyopenssl", "PIL": "pillow",
    "pkg_resources": "setuptools", "pptx": "python-pptx", "serial": "pyserial", "skimage": "scikit-image", "sklearn": "scikit-learn",
    "usb": "pyusb", "yaml": "pyyaml", "zmq": "pyzmq",
}


def modules_not_found(outputs: Iterable[str], built: Container[str] = ()) -> tuple[str, ...]:
    """The modules whose absence made a test fail, from what each said. A part of a module that is there counts only when it
    is one the project has to build, one of `built`."""
    names = itertools.chain.from_iterable(map(_NOT_FOUND.findall, outputs))
    return tuple(dict.fromkeys(name for name in names if "." not in name or name in built))


class _Named(NamedTuple):
    need: str
    elsewhere: bool  # not from PyPI


def packages_for(root: pathlib.Path, project: PythonProject, modules: Iterable[str]) -> dict[str, str]:
    """What to install for each of `modules`, with the versions the project asks for; without those it names nowhere."""
    if _has_its_own_index(root):
        return {}
    wanted = {canonical(_CALLED.get(module, module)): module for module in modules}
    named = [*_of_project(root, project), *_installed_by_ci(root)]
    elsewhere = {name_in(each.need) for each in named if each.elsewhere} | _sources(root)
    found: dict[str, str] = {}
    for name, need in ((name_in(each.need), each.need) for each in named):
        module = wanted.get(name)
        if module is not None and module not in found and name not in elsewhere and (asked := _plain(need)):
            found[module] = asked
    return {module: found[module] for module in wanted.values() if module in found}


def _has_its_own_index(root: pathlib.Path) -> bool:
    """For all its packages, as uv, Poetry and PDM have it."""
    tools = _table(pyproject_of(root), "tool")
    uv = _table(tools, "uv")
    asked = (uv.get("index"), uv.get("index-url"), uv.get("extra-index-url"), uv.get("find-links"), _table(uv, "pip"), _table(tools, "poetry").get("source"), _table(tools, "pdm").get("source"))
    return any(asked)


def _sources(root: pathlib.Path) -> set[str]:
    return set(map(canonical, _table(_table(_table(pyproject_of(root), "tool"), "uv"), "sources")))


def _table(said: dict, name: str) -> dict:
    found = said.get(name)
    return found if isinstance(found, dict) else {}


def _of_project(root: pathlib.Path, project: PythonProject) -> Iterator[_Named]:
    others = {name for name in project.files if _ANOTHER_INDEX.search(_read(root / name))}
    for place, need in needs_named(root, project):
        yield _Named(need, place in others or "@" in need)


def _read(path: pathlib.Path) -> str:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _plain(need: str) -> str:
    """With what pip alone reads left out: a comment, a marker, hashes."""
    try:
        return requirement(re.split(r"\s#|;|\s--", need)[0])
    except ValueError:
        return ""


def _installed_by_ci(root: pathlib.Path) -> Iterator[_Named]:
    files = itertools.chain.from_iterable(sorted(root.glob(pattern)) for pattern in _CI)
    for text in map(_read, itertools.islice(files, _MOST_FILES)):
        another = _SET_ANOTHER.search(text) is not None
        for line in _INSTALLS.finditer(re.sub(r"\\\r?\n", " ", text)):
            words = _ENDS.split(line["words"])[0]
            elsewhere = another or _ANOTHER_INDEX.search(words) is not None
            yield from (_Named(word, elsewhere or "@" in word) for word in _packages_in(words))


def _packages_in(words: str) -> list[str]:
    try:
        said = shlex.split(words)
    except ValueError:  # a quote that the shell closes on another line
        said = words.split()
    return [word for before, word in itertools.pairwise(["", *said]) if not word.startswith("-") and before not in _WITH_A_FILE]
