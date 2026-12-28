"""Packages whose old setup.py uses what it does not declare: uv and pip build each in an environment of its own, where that is not."""

from __future__ import annotations

import re
from collections.abc import Iterable

from candide.core.ansi import strip_ansi

SETUPTOOLS = "setuptools<82"  # the last that has pkg_resources
OF_SETUPTOOLS = "pkg_resources"
_LACKS = re.compile(r"\s*(?:ModuleNotFoundError|ImportError): No module named '([A-Za-z_]\w*)")
_BUILDING = re.compile(r"build backend returned an error|Failed to build|Call to `setuptools", re.IGNORECASE)
# simplify: only those a setup.py is known to import; another one is said as it is
_PACKAGES = {name.replace("-", "_"): name for name in ("numpy", "scipy", "torch", "pybind11", "cffi", "packaging", "six", "setuptools-scm", "pkgconfig")} | {"Cython": "cython"}


def lacked_while_built(lines: Iterable[str]) -> str | None:
    """The package, or `OF_SETUPTOOLS`, that a setup.py of others imports and does not ask for; None when it failed for another reason."""
    said = [strip_ansi(line) for line in lines]
    if not any(map(_BUILDING.search, said)):
        return None
    module = next((found[1] for line in reversed(said) if (found := _LACKS.match(line))), None)
    return module if module == OF_SETUPTOOLS else _PACKAGES.get(module)
