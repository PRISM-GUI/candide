"""KDE's syntax definitions: the index on kate-editor.org and the files it lists, kept in Candide's
cache folder. Downloaded files are data: they are parsed, never run."""

from __future__ import annotations

import collections
import logging
import os
import pathlib
import re
import tempfile
import threading
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from http.client import HTTPException

INDEX_URL = "https://kate-editor.org/syntax/update-6.33.xml"
_TIMEOUT = 30  # seconds per request
_AT_ONCE = 8
_ALL_THERE = ".all-there"  # a file of the folder
# A response bigger than this is refused: the index and every definition are far smaller.
_MAX_BYTES = 16 * 1024 * 1024
# A plain file name: no separators, no drive letters, no leading dot.
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.xml")
_LOGGER = logging.getLogger(__name__)

Fetch = Callable[[str], bytes]


class DownloadError(Exception):
    """The index or a definition could not be fetched, written or read as XML."""


# Everything a fetch, a write or a parse can raise for one file; each becomes a DownloadError.
_FAILURES = (DownloadError, OSError, HTTPException, ValueError, SyntaxError)


def default_folder() -> pathlib.Path:
    """Candide's cache: the definitions can always be downloaded again."""
    if folder := os.environ.get("CANDIDE_CACHE_DIR"):
        return pathlib.Path(folder) / "syntax"
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or pathlib.Path.home()
        return pathlib.Path(root) / "candide" / "cache" / "syntax"
    root = os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache"
    return pathlib.Path(root) / "candide" / "syntax"


def fetch_url(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT) as response:
            data = response.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError(f"bigger than {_MAX_BYTES} bytes")
            return data
    except _FAILURES as error:
        raise DownloadError(f"{url}: {error}") from error


def parse_index(xml: str) -> dict[str, tuple[str, int]]:
    """Definition name -> (url, version) for each entry of the index."""
    root = ElementTree.fromstring(xml)
    return {
        entry.get("name", ""): (entry.get("url", ""), int(entry.get("version", "")))
        for entry in root.iter("Definition")
    }


def target(folder: pathlib.Path, url: str) -> pathlib.Path | None:
    """Where the definition at `url` is written in `folder`; None when the url is not followed."""
    name = url.rsplit("/", 1)[-1]
    if urllib.parse.urlsplit(url).scheme != "https" or not _SAFE_NAME.fullmatch(name):
        return None
    path = folder / name
    return path if path.resolve().parent == folder.resolve() else None


def stale(index: dict[str, tuple[str, int]], folder: pathlib.Path) -> list[str]:
    """Names whose file is missing from `folder`, unreadable, or older than the index says."""
    return [name for name, (url, version) in index.items() if _is_stale(folder, url, version)]


def download(folder: pathlib.Path, fetch: Fetch | None = None) -> int:
    """Fetches the index, then each stale definition into `folder`. A definition that fails is
    skipped and the rest still come. Returns how many were written; raises DownloadError when
    the index fails or when nothing at all could be written."""
    fetch = fetch or fetch_url
    index = _index(fetch)
    names = stale(index, folder)
    _make_folder(folder)
    written = _fetch_all(fetch, folder, [index[name] for name in names])
    if names and not written:
        raise DownloadError("no syntax definition could be downloaded")
    if written == len(names):
        (folder / _ALL_THERE).touch()
    return written


def is_complete(folder: pathlib.Path) -> bool:
    """Not one whose download was cut short, by a window that closed or a network that went away."""
    return (folder / _ALL_THERE).is_file()


def _fetch_all(fetch: Fetch, folder: pathlib.Path, wanted: list[tuple[str, int]]) -> int:
    """How many came. On threads that Candide does not wait for when it closes, as those of a pool would make it."""
    left, came = collections.deque(wanted), []

    def work() -> None:
        while each := _taken(left):
            came.append(_fetch_into(fetch, folder, *each))

    threads = [threading.Thread(target=work, name="candide-syntax", daemon=True) for _ in range(min(_AT_ONCE, len(wanted)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return sum(came)


def _taken(left: collections.deque) -> tuple[str, int] | None:
    try:
        return left.popleft()
    except IndexError:
        return None


def _index(fetch: Fetch) -> dict[str, tuple[str, int]]:
    try:
        return parse_index(fetch(INDEX_URL).decode("utf-8"))
    except _FAILURES as error:
        raise DownloadError(f"bad syntax index: {error}") from error


def _make_folder(folder: pathlib.Path) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise DownloadError(f"{folder}: {error}") from error


def _fetch_into(fetch: Fetch, folder: pathlib.Path, url: str, version: int) -> bool:
    """One definition into `folder`. False, with a log line, when it could not be fetched or written."""
    try:
        _store(target(folder, url), _checked(fetch(url), version))
        return True
    except _FAILURES as error:
        _LOGGER.warning("syntax definition %s not downloaded: %s", url, error)
        return False


def _checked(data: bytes, version: int) -> bytes:
    # Plain ElementTree, not defusedxml: expat (Python 3.7.1+) caps entity expansion and never
    # fetches external entities, so a hostile definition can only fail to parse.
    try:
        root = ElementTree.fromstring(data)
    except SyntaxError as error:
        raise DownloadError(f"not an XML definition: {error}") from error
    if root.tag != "language":
        raise DownloadError(f"root is <{root.tag}>, not <language>")
    if int(root.get("version", "0")) < version:
        raise DownloadError(f"older than the index's version {version}")
    return data


def _is_stale(folder: pathlib.Path, url: str, version: int) -> bool:
    path = target(folder, url)
    if path is None:
        return False
    local = _local_version(path)
    return local is None or local < version


def _local_version(path: pathlib.Path) -> int | None:
    try:
        return int(ElementTree.parse(path).getroot().get("version", ""))
    except (OSError, SyntaxError, ValueError):
        return None


def _store(path: pathlib.Path, data: bytes) -> None:
    """Writes through a temporary file in the same folder, so a reader sees the old file or the new."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        os.replace(temporary, path)
    except BaseException:
        pathlib.Path(temporary).unlink(missing_ok=True)
        raise
