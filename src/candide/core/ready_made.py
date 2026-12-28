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
# uv, of a package that is only installed as it was made: "we only found wheels for `tensorflow` (v2.14.1) with the following Python ABI tags: `cp310`, `cp311`"
_ONLY_FOR = re.compile(r"You require CPython 3\.(\d+)[^\n]{0,40}, but we only found wheels for `([A-Za-z0-9][\w.-]*)` \(v([\w.!+-]+)\) with the following Python (?:ABI|version) tags?: ([^\n]+)")
# uv where it may not get a Python unasked, as Fedora's
_TO_FETCH = re.compile(r"A managed Python download is available for Python ([\w.+]{1,20}), but Python downloads are set to")
_PYTHON = re.compile(r"cp3(\d+)")
_NEWER_UV = re.compile(r"Required uv version `>=[ ]?(\d{1,4}(?:\.\d{1,5}){1,2})(?:, ?<[\d.]+)?` does not match the running version", re.ASCII)
_MOST_BYTES = 20 << 20
_TIMEOUT = 10  # seconds without a byte
_SYSTEMS = {"linux": "linux", "darwin": "macosx", "win32": "win"}
_MACHINES = {"x86_64": ("x86_64", "intel", "universal2"), "amd64": ("amd64",), "arm64": ("arm64", "universal2"), "aarch64": ("aarch64",)}


def not_built(lines: Iterable[str]) -> tuple[str, str] | None:
    """The package, and its version, that uv could not build."""
    found = [match for line in lines for match in _NOT_BUILT.findall(line)]
    return found[-1] if found else None


def made_only_for(lines: Iterable[str]) -> tuple[str, str, str] | None:
    """The package, its version, and the newest Python before the one asked for that uv says it was made for."""
    for asked, name, version, tags in (match for line in lines for match in _ONLY_FOR.findall(line)):
        if older := [int(minor) for minor in _PYTHON.findall(tags) if int(minor) < int(asked)]:
            return name, version, f"3.{max(older)}"
    return None


def python_to_fetch(lines: Iterable[str]) -> str:
    """The Python that is not on this computer, and that uv would get if it were asked."""
    return next((found[1] for line in lines if (found := _TO_FETCH.search(line))), "")


def newer_uv(lines: Iterable[str]) -> str:
    """The version of uv from which the project can be installed, when this one is before it. One that asks for an older uv gets none."""
    return next((found[1] for line in lines if (found := _NEWER_UV.search(line))), "")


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
