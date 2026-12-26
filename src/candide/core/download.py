"""What Candide downloads for itself in one archive: checked against its announced size and SHA-256, unpacked beside the copy
in use, then put in its place. Whoever calls has asked the user."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import pathlib
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException

TIMEOUT = 60  # seconds without a byte
MOST_UNPACKED = 12_000_000_000
_ROOM = 5  # times the archive's size: itself and what it becomes
_BLOCK = 1 << 20
_MOST_JSON = 2_000_000

Said = Callable[[str], None]


class DownloadError(Exception):
    """What was asked could not be fetched or is not what was announced; the message says why."""


@dataclass(frozen=True)
class Release:
    url: str
    size: int
    sha256: str


def announced(repository: str, archive: str, most_bytes: int, open_url: Callable = urllib.request.urlopen) -> Release:
    """The file of the newest release of a repository of GitHub, "maker/name", whose name is as `archive`."""
    what, page = repository.partition("/")[2], f"https://github.com/{repository}"
    try:
        with open_url(f"https://api.github.com/repos/{repository}/releases/latest", timeout=TIMEOUT) as response:
            said = json.loads(response.read(_MOST_JSON))
        found = next(asset for asset in said["assets"] if fnmatch.fnmatchcase(asset["name"], archive))
        release = Release(str(found["browser_download_url"]), int(found["size"]), str(found.get("digest") or "").removeprefix("sha256:"))
    except (OSError, HTTPException, ValueError, KeyError, StopIteration, TypeError, AttributeError) as error:
        raise DownloadError(f"cannot read the releases of {what}: {error or 'none is for this computer'}") from error
    if not release.url.startswith(f"{page}/releases/download/") or not 0 < release.size <= most_bytes or len(release.sha256) != 64:
        raise DownloadError(f"the release of {what} is not announced as usual: get it from {page}")
    return release


def install(
    release: Release, folder: pathlib.Path, holds: str, said: Said, stopped: Callable[[], bool] = lambda: False,
    open_url: Callable = urllib.request.urlopen,
) -> None:
    """The .tar.gz of `release` as `folder`, which has the name of the folder in it, where `holds` has to be. The copy in use
    works until then."""
    def ready(new: pathlib.Path) -> None:
        if not (new / folder.name / holds).exists():
            raise DownloadError("the archive is not laid out as usual: nothing was installed")

    install_as(release, folder, ready, said, stopped, open_url, inside=folder.name)


def install_as(
    release: Release, folder: pathlib.Path, ready: Callable[[pathlib.Path], None], said: Said, stopped: Callable[[], bool] = lambda: False,
    open_url: Callable = urllib.request.urlopen, inside: str = "",
) -> None:
    """The .tar.gz or .zip of `release`, or its folder `inside`, as `folder`. `ready` is given what was unpacked: it raises when
    that is not what was expected."""
    place = folder.parent
    place.mkdir(parents=True, exist_ok=True)
    if (free := shutil.disk_usage(place).free) < _ROOM * release.size:
        raise DownloadError(f"{folder.name} needs {megabytes(_ROOM * release.size)} free in {place}: there are {megabytes(free)}")
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f"{folder.name}-", dir=place))
    try:
        archive = staging / "archive.tgz"
        _download(release, archive, said, stopped, open_url)
        said("Unpacking")
        (_unzip if release.url.endswith(".zip") else _unpack)(archive, staging / "new", stopped)
        ready(staging / "new")
        _take_the_place(staging, staging / "new" / inside, folder)
    except (OSError, HTTPException, tarfile.TarError, zipfile.BadZipFile, EOFError) as error:
        raise DownloadError(f"cannot install {folder.name}: {error}") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def megabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def _download(release: Release, to: pathlib.Path, said: Said, stopped: Callable[[], bool], open_url: Callable) -> None:
    digest, got, told = hashlib.sha256(), 0, -1
    with open_url(release.url, timeout=TIMEOUT) as response, to.open("wb") as file:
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
    left = MOST_UNPACKED
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            _go_on(stopped)
            left -= member.size
            if left < 0:
                raise DownloadError("the archive is far larger than it should be: nothing was installed")
            tar.extract(member, to, filter="data")


def _unzip(archive: pathlib.Path, to: pathlib.Path, stopped: Callable[[], bool]) -> None:
    """`extract` lets no name out of the folder, and makes no link."""
    to.mkdir()
    left = MOST_UNPACKED
    with zipfile.ZipFile(archive) as file:
        for member in file.infolist():
            _go_on(stopped)
            left -= member.file_size
            if left < 0:
                raise DownloadError("the archive is far larger than it should be: nothing was installed")
            file.extract(member, to)


def _take_the_place(staging: pathlib.Path, new: pathlib.Path, folder: pathlib.Path) -> None:
    if folder.exists():
        folder.rename(staging / "old")
    new.rename(folder)


def _go_on(stopped: Callable[[], bool]) -> None:
    if stopped():
        raise DownloadError("stopped: nothing was installed")
