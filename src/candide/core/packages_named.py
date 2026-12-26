"""The package to install for a module that a project's tests did not find. The name of a module does not tell: one of that name
may be anybody's. So it is only one that the project names itself: in an extra, a group, a requirements file, or the
`pip install` lines of its CI. And none of a project that uses another index than PyPI, where the same name may be anybody's:
which of its packages come from which is not to be guessed."""

from __future__ import annotations

import itertools
import pathlib
import re
import shlex
from collections.abc import Container, Iterable, Iterator

from candide.core.files import read_regular
from candide.core.python_env import PythonProject, pyproject_of
from candide.core.python_packages import canonical, name_in, needs_named, requirement

_NOT_FOUND = re.compile(r"No module named '([^'\n]{1,200})'")
_INSTALLS = re.compile(r"\bpip3?[ \t]+install[ \t]+(?P<words>[^\n]{1,4000})")
_ENDS = re.compile(r"\s(?:&&|\|\|?|;|#)\s|;\s")  # what follows is another command
_WITH_A_FILE = ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-t", "--target")
_ANOTHER_INDEX = re.compile(r"index[-_]?url|--(?:default-|no-)?index\b|find[-_]links|\b(?:PIP|UV)_\w*INDEX|\bpip3?[ \t]+config\b|\bpip\.(?:conf|ini)\b", re.IGNORECASE)
_SHORT_FOR_IT = re.compile(r"(?<!\S)[\"']?-[A-Za-z]*[if]")  # of "pip install"
_CI = (".github/workflows/*.yml", ".github/workflows/*.yaml", ".gitlab-ci.yml")
_REQUIREMENTS = ("*requirements*.txt", "*requirements*.in", "requirements/*", "constraints*.txt")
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


def packages_for(root: pathlib.Path, folder: pathlib.Path, project: PythonProject, modules: Iterable[str]) -> dict[str, str]:
    """What to install for each of `modules`, with the versions the project asks for; without those it names nowhere. `folder`:
    where the Python project is, `root` or below it."""
    ci = [re.sub(r"\\\r?\n", " ", text) for text in _texts(root, _CI)]
    if _has_its_own_index(folder) or _uses_another_index([*ci, *_texts(root, _REQUIREMENTS), *_texts(folder, _REQUIREMENTS)]):
        return {}
    wanted = {canonical(_CALLED.get(module, module)): module for module in modules}
    needs = [*(need for _place, need in needs_named(folder, project)), *itertools.chain.from_iterable(map(_installed_by, ci))]
    elsewhere = {name_in(need) for need in needs if "@" in need} | _sources(folder)
    found: dict[str, str] = {}
    for need in needs:
        name = name_in(need)
        module = wanted.get(name)
        if module is not None and module not in found and name not in elsewhere and (asked := _plain(need)):
            found[module] = asked
    return {module: found[module] for module in wanted.values() if module in found}


def _uses_another_index(texts: Iterable[str]) -> bool:
    return any(_ANOTHER_INDEX.search(text) or any(map(_SHORT_FOR_IT.search, _commands(text))) or re.search(r"^\s*-[if]", text, re.MULTILINE) for text in texts)


def _has_its_own_index(folder: pathlib.Path) -> bool:
    """As uv, Poetry and PDM have it."""
    tools = _table(pyproject_of(folder), "tool")
    uv = _table(tools, "uv")
    asked = (uv.get("index"), uv.get("index-url"), uv.get("extra-index-url"), uv.get("find-links"), _table(uv, "pip"), _table(tools, "poetry").get("source"), _table(tools, "pdm").get("source"))
    return any(asked) or (folder / "uv.toml").exists()


def _sources(folder: pathlib.Path) -> set[str]:
    return set(map(canonical, _table(_table(_table(pyproject_of(folder), "tool"), "uv"), "sources")))


def _table(said: dict, name: str) -> dict:
    found = said.get(name)
    return found if isinstance(found, dict) else {}


def _texts(root: pathlib.Path, patterns: tuple[str, ...]) -> list[str]:
    files = itertools.chain.from_iterable(sorted(root.glob(pattern)) for pattern in patterns)
    return [_read(file) for file in itertools.islice(files, _MOST_FILES)]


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


def _commands(text: str) -> list[str]:
    """What each "pip install" of `text` is given."""
    return [_ENDS.split(line["words"])[0] for line in _INSTALLS.finditer(text)]


def _installed_by(text: str) -> Iterator[str]:
    return itertools.chain.from_iterable(map(_packages_in, _commands(text)))


def _packages_in(words: str) -> list[str]:
    try:
        said = shlex.split(words)
    except ValueError:  # a quote that the shell closes on another line
        said = words.split()
    return [word for before, word in itertools.pairwise(["", *said]) if not word.startswith("-") and before not in _WITH_A_FILE]
