"""The package to install for a module that a project's tests did not find. The name of a module does not tell: one of that name
may be anybody's. So it is only one that the project names itself: in an extra, a group, a requirements file, or the
`pip install` lines of its CI."""

from __future__ import annotations

import itertools
import pathlib
import re
import shlex
from collections.abc import Container, Iterable, Iterator

from candide.core.files import read_regular
from candide.core.python_env import PythonProject
from candide.core.python_packages import canonical, name_in, needs_named, requirement

_NOT_FOUND = re.compile(r"No module named '([^'\n]{1,200})'")
_INSTALLS = re.compile(r"\bpip3?[ \t]+install[ \t]+(?P<words>[^\n]{1,4000})")
_ENDS = re.compile(r"\s(?:&&|\|\|?|;|#)\s|;\s")  # what follows is another command
_WITH_A_FILE = ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-t", "--target", "-i", "--index-url", "--extra-index-url", "-f", "--find-links")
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


def packages_for(root: pathlib.Path, project: PythonProject, modules: Iterable[str]) -> dict[str, str]:
    """What to install for each of `modules`, with the versions the project asks for; without those it names nowhere."""
    wanted = {canonical(_CALLED.get(module, module)): module for module in modules}
    found: dict[str, str] = {}
    for need in itertools.chain((need for _place, need in needs_named(root, project)), _installed_by_ci(root)):
        module = wanted.get(name_in(need))
        if module is not None and module not in found and (asked := _plain(need)):
            found[module] = asked
    return {module: found[module] for module in wanted.values() if module in found}


def _plain(need: str) -> str:
    """With what pip alone reads left out: a comment, a marker, hashes."""
    try:
        return requirement(re.split(r"\s#|;|\s--", need)[0])
    except ValueError:
        return ""


def _installed_by_ci(root: pathlib.Path) -> Iterator[str]:
    files = itertools.chain.from_iterable(sorted(root.glob(pattern)) for pattern in _CI)
    for file in itertools.islice(files, _MOST_FILES):
        try:
            text = read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in _INSTALLS.finditer(re.sub(r"\\\r?\n", " ", text)):
            yield from _packages_in(_ENDS.split(line["words"])[0])


def _packages_in(words: str) -> list[str]:
    try:
        said = shlex.split(words)
    except ValueError:  # a quote that the shell closes on another line
        said = words.split()
    return [word for before, word in itertools.pairwise(["", *said]) if not word.startswith("-") and before not in _WITH_A_FILE]
