"""KDE's syntax definitions: the index on kate-editor.org and the files it lists, kept in a folder
of Candide's own. Downloaded files are data: they are parsed, never run."""

from __future__ import annotations

import os
import pathlib
import tempfile
import urllib.request
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable

INDEX_URL = "https://kate-editor.org/syntax/update-6.33.xml"
_TIMEOUT = 30  # seconds per request

Fetch = Callable[[str], bytes]


class DownloadError(Exception):
    """The index or a definition could not be fetched or is not XML."""


def fetch_url(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=_TIMEOUT) as response:
            return response.read()
    except (OSError, ValueError) as error:
        raise DownloadError(f"{url}: {error}") from error


def parse_index(xml: str) -> dict[str, tuple[str, int]]:
    """Definition name -> (url, version) for each entry of the index."""
    root = ElementTree.fromstring(xml)
    return {
        entry.get("name", ""): (entry.get("url", ""), int(entry.get("version", "")))
        for entry in root.iter("Definition")
    }


def stale(index: dict[str, tuple[str, int]], folder: pathlib.Path) -> list[str]:
    """Names whose file is missing from `folder`, unreadable, or older than the index says."""
    return [
        name
        for name, (url, version) in index.items()
        if _is_stale(folder / _file_name(url), version)
    ]


def download(folder: pathlib.Path, fetch: Fetch | None = None) -> int:
    """Fetches the index, then each stale definition into `folder`. Returns how many were written."""
    fetch = fetch or fetch_url
    index = _index(fetch)
    names = stale(index, folder)
    folder.mkdir(parents=True, exist_ok=True)
    for url, _version in (index[name] for name in names):
        _store(folder / _file_name(url), _checked(fetch(url)))
    return len(names)


def _index(fetch: Fetch) -> dict[str, tuple[str, int]]:
    try:
        return parse_index(fetch(INDEX_URL).decode("utf-8"))
    except (SyntaxError, ValueError, TypeError) as error:
        raise DownloadError(f"bad syntax index: {error}") from error


def _file_name(url: str) -> str:
    name = url.rsplit("/", 1)[-1]
    if name in ("", ".", "..") or pathlib.PurePosixPath(name).name != name:
        raise DownloadError(f"no file name in {url!r}")
    return name


def _checked(data: bytes) -> bytes:
    try:
        ElementTree.fromstring(data)
    except SyntaxError as error:
        raise DownloadError(f"not an XML definition: {error}") from error
    return data


def _is_stale(path: pathlib.Path, version: int) -> bool:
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
