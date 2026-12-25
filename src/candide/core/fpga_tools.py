"""The FPGA tools: the user's own on the PATH first, else those of oss-cad-suite in Candide's data folder, one copy for
every project. How that copy is found, checked and unpacked; whoever calls has asked the user."""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import platform
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException

from candide.core.programs import find
from candide.core.tools import tools_dir

SUITE = "oss-cad-suite"
PAGE = "https://github.com/YosysHQ/oss-cad-suite-build"
_LATEST = "https://api.github.com/repos/YosysHQ/oss-cad-suite-build/releases/latest"
_DOWNLOADS = f"{PAGE}/releases/download/"
_SYSTEMS = {
    ("linux", "x86_64"): "linux-x64", ("linux", "aarch64"): "linux-arm64",
    ("darwin", "arm64"): "darwin-arm64", ("win32", "amd64"): "windows-x64",
}
_TIMEOUT = 60  # seconds without a byte
_MOST_JSON = 2_000_000
_MOST_BYTES = 3_000_000_000  # of the archive; it is 0.7 GB
_MOST_UNPACKED = 12_000_000_000
_ROOM = 5  # times the archive's size: itself and what it becomes
_BLOCK = 1 << 20

Said = Callable[[str], None]


class DownloadError(Exception):
    """The tools could not be fetched or are not what was announced; the message says why."""


@dataclass(frozen=True)
class Release:
    url: str
    size: int
    sha256: str


def suite_dir() -> pathlib.Path:
    return tools_dir().parent / SUITE


def program(name: str, root: pathlib.Path) -> str | None:
    """Never one of the project at `root`."""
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
        with open_url(_LATEST, timeout=_TIMEOUT) as response:
            said = json.loads(response.read(_MOST_JSON))
        found = [asset for asset in said["assets"] if asset["name"].startswith(f"{SUITE}-{made_for}-") and asset["name"].endswith(".tgz")]
        release = Release(str(found[0]["browser_download_url"]), int(found[0]["size"]), str(found[0].get("digest") or "").removeprefix("sha256:"))
    except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        raise DownloadError(f"cannot read the releases of {SUITE}: {error}") from error
    if not release.url.startswith(_DOWNLOADS) or not 0 < release.size <= _MOST_BYTES or len(release.sha256) != 64:
        raise DownloadError(f"the release of {SUITE} is not announced as usual: get it from {PAGE}")
    return release


def install(release: Release, said: Said, stopped: Callable[[], bool] = lambda: False, open_url: Callable = urllib.request.urlopen) -> None:
    """Downloads, checks and unpacks beside the copy in use, then takes its place: that one works until then."""
    place = suite_dir().parent
    place.mkdir(parents=True, exist_ok=True)
    if (free := shutil.disk_usage(place).free) < _ROOM * release.size:
        raise DownloadError(f"{SUITE} needs {megabytes(_ROOM * release.size)} free in {place}: there are {megabytes(free)}")
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f"{SUITE}-", dir=place))
    try:
        archive = staging / "archive.tgz"
        _download(release, archive, said, stopped, open_url)
        said("Unpacking")
        _unpack(archive, staging / "new", stopped)
        _take_the_place(staging)
    except (OSError, HTTPException, tarfile.TarError, EOFError) as error:
        raise DownloadError(f"cannot install {SUITE}: {error}") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def megabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def _download(release: Release, to: pathlib.Path, said: Said, stopped: Callable[[], bool], open_url: Callable) -> None:
    digest, got, told = hashlib.sha256(), 0, -1
    with open_url(release.url, timeout=_TIMEOUT) as response, to.open("wb") as file:
        if not response.geturl().startswith("https://"):
            raise DownloadError("the download leaves https")
        while block := response.read(_BLOCK):
            _go_on(stopped)
            digest.update(block)
            file.write(block)
            got += len(block)
            if got > release.size:
                break
            if (tenth := 10 * got // release.size) != told:
                told = tenth
                said(f"Downloaded {megabytes(got)} of {megabytes(release.size)}")
    if got != release.size or digest.hexdigest() != release.sha256:
        raise DownloadError("what was downloaded is not what was announced: nothing was installed")


def _unpack(archive: pathlib.Path, to: pathlib.Path, stopped: Callable[[], bool]) -> None:
    """The data filter lets no path or link out of the folder, and makes no device."""
    to.mkdir()
    left = _MOST_UNPACKED
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            _go_on(stopped)
            left -= member.size
            if left < 0:
                raise DownloadError("the archive is far larger than it should be: nothing was installed")
            tar.extract(member, to, filter="data")
    if not (to / SUITE / "bin").is_dir():
        raise DownloadError("the archive is not laid out as usual: nothing was installed")


def _take_the_place(staging: pathlib.Path) -> None:
    if suite_dir().exists():
        suite_dir().rename(staging / "old")
    (staging / "new" / SUITE).rename(suite_dir())


def _go_on(stopped: Callable[[], bool]) -> None:
    if stopped():
        raise DownloadError("stopped: nothing was installed")
