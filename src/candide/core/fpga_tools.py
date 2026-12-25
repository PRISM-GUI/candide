"""The FPGA tools: the user's own on the PATH first, else those of oss-cad-suite in Candide's data folder, one copy for
every project. How that copy is found, checked and unpacked; whoever calls has asked the user."""

from __future__ import annotations

import json
import logging
import os
import pathlib
import platform
import sys
import urllib.request
from collections.abc import Callable
from http.client import HTTPException

from candide.core import download
from candide.core.download import TIMEOUT, DownloadError, Release, Said, megabytes
from candide.core.programs import find
from candide.core.tools import tools_dir

_LOGGER = logging.getLogger(__name__)
SUITE = "oss-cad-suite"
PAGE = "https://github.com/YosysHQ/oss-cad-suite-build"
_LATEST = "https://api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/latest"
_DOWNLOADS = f"{PAGE}/releases/download/"
_SYSTEMS = {
    ("linux", "x86_64"): "linux-x64", ("linux", "aarch64"): "linux-arm64",
    ("darwin", "arm64"): "darwin-arm64", ("win32", "amd64"): "windows-x64",
}
_MOST_JSON = 2_000_000


class NotInstalled(Exception):
    """A program that is needed is not there: Set Up Tools gets it."""


_MOST_BYTES = 3_000_000_000  # of the archive; it is 0.7 GB


def suite_dir() -> pathlib.Path:
    """A folder without a space if there is one: many of the suite's scripts, and the make that Verilator builds with, take
    none, and a Mac's own place for such data is "Application Support". A folder the user named is taken as it is."""
    if os.environ.get("CANDIDE_DATA_DIR"):
        return tools_dir().parent / SUITE
    usual, plain = tools_dir().parent, pathlib.Path.home() / ".local" / "share" / "candide"
    return (plain if " " in str(usual) and " " not in str(plain) else usual) / SUITE


def _bring_over() -> None:
    """The copy an older Candide put in the folder with a space moves: it finds its files from where it is."""
    old, now = tools_dir().parent / SUITE, suite_dir()
    if old == now or now.exists() or not old.is_dir():
        return
    try:
        now.parent.mkdir(parents=True, exist_ok=True)
        old.rename(now)
    except OSError as error:
        _LOGGER.warning("cannot move %s to %s: %s", old, now, error)


def program(name: str, root: pathlib.Path) -> str | None:
    """Never one of the project at `root`."""
    _bring_over()
    return find(name, outside=[root]) or find(name, [str(suite_dir() / "bin")], outside=[root])


def environment(windows: bool = os.name == "nt") -> dict[str, str]:
    """What the suite's programs need: elsewhere they find their own libraries."""
    if not windows or not suite_dir().is_dir():
        return {}
    return {"PATH": os.pathsep.join([os.environ.get("PATH", ""), str(suite_dir() / "bin"), str(suite_dir() / "lib")])}


def has_release(system: str = sys.platform, machine: str = "") -> bool:
    return (system, (machine or platform.machine()).lower()) in _SYSTEMS


def latest(open_url: Callable = urllib.request.urlopen, system: str = sys.platform, machine: str = "") -> Release:
    """The newest one for this computer, as GitHub announces it."""
    made_for = _SYSTEMS.get((system, (machine or platform.machine()).lower()))
    if made_for is None:
        raise DownloadError(f"{SUITE} is not made for this computer")
    try:
        with open_url(_LATEST, timeout=TIMEOUT) as response:
            said = json.loads(response.read(_MOST_JSON))
        found = [asset for asset in said["assets"] if asset["name"].startswith(f"{SUITE}-{made_for}-") and asset["name"].endswith(".tgz")]
        release = Release(str(found[0]["browser_download_url"]), int(found[0]["size"]), str(found[0].get("digest") or "").removeprefix("sha256:"))
    except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        raise DownloadError(f"cannot read the releases of {SUITE}: {error}") from error
    if not release.url.startswith(_DOWNLOADS) or not 0 < release.size <= _MOST_BYTES or len(release.sha256) != 64:
        raise DownloadError(f"the release of {SUITE} is not announced as usual: get it from {PAGE}")
    return release


def install(release: Release, said: Said, stopped: Callable[[], bool] = lambda: False, open_url: Callable = urllib.request.urlopen) -> None:
    download.install(release, suite_dir(), "bin", said, stopped, open_url)
