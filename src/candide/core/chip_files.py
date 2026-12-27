"""The register files (CMSIS-SVD) of the chips of the boards: the ones the cmsis-svd-data collection lists, and the copy Candide
fetched for itself in its data folder, checked against the size and the SHA-1 the collection announces. A file is data: it is read,
never run. Whoever calls has asked the user."""

from __future__ import annotations

import functools
import hashlib
import json
import pathlib
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http.client import HTTPException

from candide.core import chip_registers, download
from candide.core.files import write_bytes_atomic
from candide.core.tools import tools_dir

FOLDER = "chips"  # in Candide's data folder, beside the programs it downloaded
_INDEX = pathlib.Path(__file__).with_name("chip_files.json")
_TIMEOUT = download.TIMEOUT  # seconds without a byte
_NOT_THE_ONE = "what was downloaded is not what was announced: nothing was kept"


@dataclass(frozen=True)
class ChipFile:
    """A file the collection lists: its name in it, its size and git's own SHA-1 of its bytes."""

    name: str
    size: int
    sha1: str
    url: str

    @property
    def file_name(self) -> str:
        return pathlib.PurePosixPath(self.name).name


def listed(chip: str) -> ChipFile | None:
    """The file of a chip among those the collection lists; None when it lists none of them, or there is no chip."""
    if not chip:
        return None
    index = _index()
    name = chip_registers.file_for(chip, index["files"])
    if not name:
        return None
    size, sha1 = index["files"][name]
    return ChipFile(name, size, sha1, f"https://raw.githubusercontent.com/{index['repository']}/{index['commit']}/data/{name}")


def kept(chip: str) -> pathlib.Path | None:
    """The file already fetched for a chip, when it is there with the size the collection gives."""
    found = listed(chip)
    if found is None:
        return None
    path = _folder() / found.file_name
    try:
        return path if path.stat().st_size == found.size else None
    except OSError:
        return None


def fetch(chip: str, said: download.Said = lambda text: None, open_url: Callable = urllib.request.urlopen) -> pathlib.Path:
    """The file of a chip, fetched when it is not kept yet, and where it is."""
    found = listed(chip)
    if found is None:
        raise download.DownloadError(f"no register file of the {chip} is known")
    if (here := kept(chip)) is not None:
        return here
    said(f"Getting {found.file_name}")
    data = _downloaded(found, chip, open_url)
    folder = _folder()
    folder.mkdir(parents=True, exist_ok=True)
    write_bytes_atomic(folder / found.file_name, data, 0o644)
    return folder / found.file_name


def _downloaded(found: ChipFile, chip: str, open_url: Callable) -> bytes:
    """What the collection announced, or what is wrong with what came."""
    try:
        with open_url(found.url, timeout=_TIMEOUT) as response:
            if not response.geturl().startswith("https://"):
                raise download.DownloadError(_NOT_THE_ONE)
            data = response.read(found.size + 1)  # one more tells of a longer file
    except (OSError, HTTPException) as error:
        raise download.DownloadError(f"cannot get the registers of the {chip}: {error}") from error
    if len(data) != found.size or _git_sha1(data) != found.sha1:
        raise download.DownloadError(_NOT_THE_ONE)
    return data


def _git_sha1(data: bytes) -> str:
    """git's own SHA-1 of a file: of its header and its bytes."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _folder() -> pathlib.Path:
    """Where they are kept, beside the programs Candide downloaded."""
    return tools_dir().parent / FOLDER


@functools.cache
def _index() -> dict:
    """What the collection lists, read once."""
    return json.loads(_INDEX.read_text(encoding="utf-8"))
