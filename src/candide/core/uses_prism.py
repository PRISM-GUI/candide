"""Whether a project's programs have windows made with PRISM: by what its build and its package say they need."""

from __future__ import annotations

import pathlib
import re
from collections.abc import Collection

from candide.core.files import read_regular

_MOST_BYTES = 1 << 20
_SAID_IN = {
    "meson.build": re.compile(r"""dependency\(\s*['"]prism['"]|project\(\s*['"]prism['"]"""),
    "CMakeLists.txt": re.compile(r"""find_package\(\s*prism\b|prism::"""),
    "pyproject.toml": re.compile(r"""['"]prism-gui\b"""),
    "requirements.txt": re.compile(r"^prism-gui\b", re.MULTILINE),
}
_IMPORT = re.compile(r"^\s*(?:import|from)\s+prism\b", re.MULTILINE)
_WRAP = "subprojects/prism.wrap"


def uses_prism(root: pathlib.Path, files: Collection[str]) -> bool:
    return _WRAP in files or any(name in files and said.search(_text(root / name)) for name, said in _SAID_IN.items())


def imports_prism(python: str) -> bool:
    return _IMPORT.search(python) is not None


def _text(path: pathlib.Path) -> str:
    try:
        return read_regular(path, _MOST_BYTES, allow_symlink=False).decode("utf-8", "replace")
    except OSError:
        return ""
