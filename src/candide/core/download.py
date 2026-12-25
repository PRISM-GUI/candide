"""What Candide downloads for itself in one archive: checked against its announced size and SHA-256, unpacked beside the copy
in use, then put in its place. Whoever calls has asked the user."""

from __future__ import annotations

import hashlib
import pathlib
import shutil
import tarfile
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException

TIMEOUT = 60  # seconds without a byte
MOST_UNPACKED = 12_000_000_000
_ROOM = 5  # times the archive's size: itself and what it becomes
_BLOCK = 1 << 20

Said = Callable[[str], None]


class DownloadError(Exception):
    """What was asked could not be fetched or is not what was announced; the message says why."""


@dataclass(frozen=True)
class Release:
    url: str
    size: int
    sha256: str


def install(
    release: Release, folder: pathlib.Path, holds: str, said: Said, stopped: Callable[[], bool] = lambda: False,
    open_url: Callable = urllib.request.urlopen,
) -> None:
    """The .tar.gz of `release` as `folder`, which has the name of the folder in it, where `holds` has to be. The copy in use
    works until then."""
    place = folder.parent
    place.mkdir(parents=True, exist_ok=True)
    if (free := shutil.disk_usage(place).free) < _ROOM * release.size:
        raise DownloadError(f"{folder.name} needs {megabytes(_ROOM * release.size)} free in {place}: there are {megabytes(free)}")
    staging = pathlib.Path(tempfile.mkdtemp(prefix=f"{folder.name}-", dir=place))
    try:
        archive = staging / "archive.tgz"
        _download(release, archive, said, stopped, open_url)
        said("Unpacking")
        _unpack(archive, staging / "new", stopped)
        if not (staging / "new" / folder.name / holds).exists():
            raise DownloadError("the archive is not laid out as usual: nothing was installed")
        _take_the_place(staging, folder)
    except (OSError, HTTPException, tarfile.TarError, EOFError) as error:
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


def _take_the_place(staging: pathlib.Path, folder: pathlib.Path) -> None:
    if folder.exists():
        folder.rename(staging / "old")
    (staging / "new" / folder.name).rename(folder)


def _go_on(stopped: Callable[[], bool]) -> None:
    if stopped():
        raise DownloadError("stopped: nothing was installed")
