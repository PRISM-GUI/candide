"""Programs their makers publish on GitHub, an archive for each system: found, downloaded, checked against the SHA-256 GitHub
announces, and kept in Candide's data folder. A language's file says where: `release = { repository = "maker/name",
linux-x86_64 = "name-linux.tar.gz", ... }`, "*" standing for what changes from one version to the next. Whoever calls has asked the user."""

from __future__ import annotations

import os
import pathlib
import platform
import sys
import urllib.request
from collections.abc import Callable, Mapping

from candide.core import download
from candide.core.tools import tools_dir

_MOST_BYTES = 200_000_000  # of an archive
_NAMES = {"aarch64": "arm64", "amd64": "x86_64"}
_SYSTEMS = {"darwin": "macos", "win32": "windows"}
_PLACES = ("", "bin/", "*/", "*/bin/")  # of the program in the archive
_VERSION = "candide-sha256"  # the file that says which archive is here


def archive_for(release: Mapping[str, str], system: str = sys.platform, machine: str = "") -> str:
    """The name of this computer's archive; nothing when there is none."""
    machine = (machine or platform.machine()).lower()
    return release.get(f"{_SYSTEMS.get(system, system)}-{_NAMES.get(machine, machine)}", "")


def program(name: str, release: Mapping[str, str]) -> pathlib.Path | None:
    """Where it is, when it was installed."""
    if not release:
        return None
    return _program_in(_folder(release), name)


def install(name: str, release: Mapping[str, str], said: download.Said = lambda text: None, open_url: Callable = urllib.request.urlopen) -> bool:
    """The newest one; whether it was not there yet."""
    archive = archive_for(release)
    if not archive:
        raise download.DownloadError(f"{name} is not made for this computer")
    newest = download.announced(release["repository"], archive, _MOST_BYTES, open_url)
    folder = _folder(release)
    if program(name, release) is not None and _version(folder) == newest.sha256:
        return False

    def ready(fresh: pathlib.Path) -> None:
        if (found := _program_in(fresh, name)) is None:
            raise download.DownloadError("the archive is not laid out as usual: nothing was installed")
        found.chmod(0o755)  # a .zip does not say it
        (fresh / _VERSION).write_text(newest.sha256, encoding="ascii")

    download.install_as(newest, folder, ready, said, open_url=open_url)
    return True


def _program_in(folder: pathlib.Path, name: str) -> pathlib.Path | None:
    file = f"{name}.exe" if os.name == "nt" else name
    return next((found for place in _PLACES for found in folder.glob(place + file) if found.is_file()), None)


def _folder(release: Mapping[str, str]) -> pathlib.Path:
    return tools_dir().parent / "programs" / release["repository"].replace("/", "_")


def _version(folder: pathlib.Path) -> str:
    file = folder / _VERSION
    return file.read_text(encoding="ascii") if file.is_file() else ""
