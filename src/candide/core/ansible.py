"""Ansible collections: another one that the tests of this one need."""

from __future__ import annotations

import pathlib
import re
import shlex
from collections.abc import Iterable

from candide.core.files import read_regular

_LACKS = re.compile(r"No module named 'ansible_collections\.([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)")
_NO_ANSIBLE = "No module named 'ansible'"
_NAMED_IN = ("galaxy.yml", "requirements.yml", "tests/requirements.yml", "tests/unit/requirements.yml", "tests/integration/requirements.yml")
_MOST_BYTES = 200_000


def lacking(lines: Iterable[str]) -> str:
    """The first collection that is not installed, from what the tests printed; "" when that is not what they lack, or when Ansible is not
    there, which installs them."""
    said = list(lines)
    return "" if any(_NO_ANSIBLE in line for line in said) else next((found[1] for line in said if (found := _LACKS.search(line))), "")


def installing(root: pathlib.Path, python: pathlib.Path | None, collection: str) -> str:
    """The command that gets `collection`, with the project's own Ansible; "" for one that the project does not name: a test may print anything."""
    if not any(_names(root / file, collection) for file in _NAMED_IN):
        return ""
    own = python.parent / "ansible-galaxy" if python is not None else None
    program = shlex.quote(str(own)) if own is not None and own.is_file() else "ansible-galaxy"
    return f"{program} collection install {collection}"


def _names(file: pathlib.Path, collection: str) -> bool:
    try:
        text = read_regular(file, _MOST_BYTES, allow_symlink=False).decode("utf-8", errors="replace")
    except OSError:
        return False
    return re.search(rf"(?<![\w.]){re.escape(collection)}(?![\w.])", text) is not None
