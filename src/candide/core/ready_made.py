"""For which Python a package was last made ready to install: with a newer one it is compiled, and an old package then often is not."""

from __future__ import annotations

import json
import platform
import re
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from http.client import HTTPException

_NOT_BUILT = re.compile(r"Failed to build `([A-Za-z0-9][\w.-]*)==([\w.!+-]+)`")  # as uv says it
_PYTHON = re.compile(r"cp3(\d+)")
_MOST_BYTES = 20 << 20
_TIMEOUT = 10  # seconds without a byte
_SYSTEMS = {"linux": "linux", "darwin": "macosx", "win32": "win"}
_MACHINES = {"x86_64": ("x86_64", "intel", "universal2"), "amd64": ("amd64",), "arm64": ("arm64", "universal2"), "aarch64": ("aarch64",)}


def not_built(lines: Iterable[str]) -> tuple[str, str] | None:
    """The package, and its version, that uv could not build."""
    found = [match for line in lines for match in _NOT_BUILT.findall(line)]
    return found[-1] if found else None


def last_python(
    name: str, version: str, open_url: Callable = urllib.request.urlopen, system: str = sys.platform, machine: str = platform.machine(),
) -> str:
    """The newest Python for which PyPI has this version of the package ready to install here; "" when it has none, or does not answer."""
    address = f"https://pypi.org/pypi/{urllib.parse.quote(name, safe='')}/{urllib.parse.quote(version, safe='')}/json"
    try:
        with open_url(address, timeout=_TIMEOUT) as response:
            files = json.loads(response.read(_MOST_BYTES))["urls"]
        names = [str(each["filename"]) for each in files if not each.get("yanked")]
    except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
        return ""
    minors = [int(minor) for each in names if _is_for(each, system, machine) for minor in _PYTHON.findall(each.split("-")[-3])]
    return f"3.{max(minors)}" if minors else ""


def _is_for(file: str, system: str, machine: str) -> bool:
    parts = file.removesuffix(".whl").split("-")
    if not file.endswith(".whl") or len(parts) < 5 or parts[-2] == "abi3":  # that one does for every newer Python
        return False
    ends = _MACHINES.get(machine.lower(), (machine.lower(),))
    return _SYSTEMS.get(system, system) in parts[-1] and parts[-1].endswith(ends)
