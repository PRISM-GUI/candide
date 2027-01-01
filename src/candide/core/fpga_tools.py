"""The FPGA tools: the user's own on the PATH first, else those of oss-cad-suite in Candide's data folder, one copy for
every project. How that copy is found, checked and unpacked; whoever calls has asked the user."""

from __future__ import annotations

import logging
import os
import pathlib
import platform
import sys
import urllib.request
from collections.abc import Callable

from candide.core import download
from candide.core.download import TIMEOUT, DownloadError, Release, Said, megabytes
from candide.core.files import when_not_read
from candide.core.programs import find
from candide.core.tools import tools_dir

_LOGGER = logging.getLogger(__name__)
SUITE = "oss-cad-suite"
_REPOSITORY = "YosysHQ/oss-cad-suite-build"
PAGE = f"https://github.com/{_REPOSITORY}"
_SYSTEMS = {
    ("linux", "x86_64"): "linux-x64", ("linux", "aarch64"): "linux-arm64",
    ("darwin", "arm64"): "darwin-arm64", ("win32", "amd64"): "windows-x64",
}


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
        when_not_read(lambda: old.rename(now))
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


def after(path: str) -> str:
    """The PATH `path`, then the tools' folder, there already or not: what the user has comes first, and what is installed later is found."""
    return os.pathsep.join(filter(None, [path, str(suite_dir() / "bin")]))


def has_release(system: str = sys.platform, machine: str = "") -> bool:
    return (system, (machine or platform.machine()).lower()) in _SYSTEMS


def latest(open_url: Callable = urllib.request.urlopen, system: str = sys.platform, machine: str = "") -> Release:
    """The newest one for this computer, as GitHub announces it."""
    made_for = _SYSTEMS.get((system, (machine or platform.machine()).lower()))
    if made_for is None:
        raise DownloadError(f"{SUITE} is not made for this computer")
    return download.announced(_REPOSITORY, f"{SUITE}-{made_for}-*.tgz", _MOST_BYTES, open_url)


def install(release: Release, said: Said, stopped: Callable[[], bool] = lambda: False, open_url: Callable = urllib.request.urlopen) -> None:
    download.install(release, suite_dir(), "bin", said, stopped, open_url)
