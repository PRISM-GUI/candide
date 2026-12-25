"""The pictures a Markdown page names, from the project's folder or from the web.

Anybody writes a page, so: over https only, files of the project only, nothing large, and the pixels of a
picture are counted before it is decoded."""

from __future__ import annotations

import pathlib
import re
import struct
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import NamedTuple

from candide.core.formula_pictures import FORMULA, draw_formula
from candide.core.files import read_regular
from candide.core.svg_draw import draw_svg, draw_webp

_MOST_BYTES = 20 * 1024 * 1024
_MOST_PIXELS = 50_000_000
_SECONDS = 15
_GITHUB_HOSTS = {
    "github.com",
    *(f"{name}.githubusercontent.com" for name in (
        "avatars", "camo", "media", "objects", "private-user-images", "raw", "release-assets", "user-images",
    )),
    "github-production-user-asset-6210df.s3.amazonaws.com",  # where github.com/user-attachments leads
}
_GITHUB_PAGE = re.compile(r"(https://github\.com/[^/]+/[^/]+)/blob/")


class PageImage(NamedTuple):
    data: bytes  # a file PRISM reads
    scale: float  # its pixels per unit
    depth: float | None = None  # among words, how far below the line they stand on it goes


def is_web(address: str) -> bool:
    return address.lower().startswith(("https://", "http://", "//"))


def is_on_github(address: str) -> bool:
    """Whether GitHub itself hosts it, as it does what people paste in an issue."""
    try:
        parts = urllib.parse.urlsplit(address, scheme="https")
        return parts.scheme == "https" and parts.hostname in _GITHUB_HOSTS
    except ValueError:
        return False


def asked_as(address: str) -> str | None:
    """The web address as it is asked for, with what does not show in it written out; None when it is not asked at all."""
    asked = _quoted(_whole(address))
    return asked if asked.lower().startswith("https://") and host_of(asked) else None


def host_of(address: str) -> str:
    try:
        return urllib.parse.urlsplit(_whole(address)).hostname or ""
    except ValueError:
        return ""


def same_place(address: str) -> Callable[[str], bool]:
    """What may be asked for `address`: its own host, or GitHub's others for one of GitHub's."""
    host, on_github = host_of(address), is_on_github(address)
    return lambda other: host_of(other) == host or (on_github and is_on_github(other))


def in_project(address: str, root: pathlib.Path) -> str:
    """An agent names a file of the project by its whole path too: that one as a page of the project writes it."""
    path = pathlib.Path(urllib.parse.unquote(address))
    if path.is_absolute() and path.is_relative_to(root):
        return "/" + urllib.parse.quote(path.relative_to(root).as_posix())
    return address


def _whole(address: str) -> str:
    return f"https:{address}" if address.startswith("//") else address


def _quoted(address: str) -> str:
    return urllib.parse.quote(address, safe="%/:=&?~#+!$,;'@()*[]")


def places_of(address: str, text: str) -> list[tuple[int, int, int]]:
    """Where `text` names it: the line, from 0, and its first and last column, in UTF-16 as facts count."""
    named = re.compile(rf"(?<![\w./%-]){re.escape(address)}(?![\w%-])")
    return [
        (at, *(len(line[:end].encode("utf-16-le", "surrogatepass")) // 2 for end in found.span()))
        for at, line in enumerate(text.split("\n"))
        for found in named.finditer(line)
    ]


def load(
    address: str, page: pathlib.Path, root: pathlib.Path, allowed: Callable[[str], bool] = lambda address: True, light: bool = False
) -> PageImage:
    """`address` as written in the file `page` of the project `root`; OSError or ValueError when there is none to show.
    `allowed`: the web addresses that may be asked, one it is sent on to as well. `light`: for a light window."""
    if address.startswith(FORMULA):
        return PageImage(*draw_formula(address, light))
    return image_of(_from_web(address, allowed) if is_web(address) else _from_project(address, page, root))


def image_of(data: bytes) -> PageImage:
    """ValueError for what is no picture, or one too large to decode."""
    head = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith((b"<svg", b"<?xml", b"<!--", b"<!DOCTYPE svg")):
        return PageImage(*draw_svg(data))
    width, height = size_of(data)
    if width * height > _MOST_PIXELS:
        raise ValueError("it has too many pixels")
    if _is_webp(data):
        return PageImage(*draw_webp(data, width, height))
    return PageImage(data, 1.0)


def file_of(address: str, page: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    """The project's file at `address`, there or not; ValueError for one that is elsewhere."""
    path = urllib.parse.unquote(re.split(r"[?#]", address, maxsplit=1)[0])
    # A backslash or a drive names a share on Windows: looking for it there would tell its host who the user is.
    if not path or "\\" in path or re.match(r"[A-Za-z][\w+.-]*:", path.lstrip("/")):
        raise ValueError("it is no file of the project")
    file = (root / path.lstrip("/") if path.startswith("/") else page.parent / path).resolve()  # "/": as GitHub reads it
    if not file.is_relative_to(root.resolve()):
        raise ValueError("it is outside the project")
    return file


def _from_project(address: str, page: pathlib.Path, root: pathlib.Path) -> bytes:
    return read_regular(file_of(address, page, root), _MOST_BYTES, allow_symlink=False)


class _OnlyAllowed(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed: Callable[[str], bool]):
        self._allowed = allowed

    def redirect_request(self, request, file, code, message, headers, address):
        _check(address, self._allowed)
        return super().redirect_request(request, file, code, message, headers, address)


def _check(address: str, allowed: Callable[[str], bool]) -> None:
    if not address.lower().startswith("https://"):
        raise ValueError("it is not on a secure address")
    if not allowed(address):
        raise ValueError("it is on a host that is not asked from here")


def _from_web(address: str, allowed: Callable[[str], bool]) -> bytes:
    address = _whole(address)
    _check(address, allowed)
    address = _GITHUB_PAGE.sub(r"\1/raw/", address)  # the file, not the page that shows it
    request = urllib.request.Request(_quoted(address), headers={"User-Agent": "Candide"})
    with urllib.request.build_opener(_OnlyAllowed(allowed)).open(request, timeout=_SECONDS) as answer:
        data = answer.read(_MOST_BYTES + 1)
    if len(data) > _MOST_BYTES:
        raise ValueError("it is too large")
    return data


def size_of(data: bytes) -> tuple[int, int]:
    """A PNG's, GIF's, JPEG's or WebP's width and height, as its header says."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if data.startswith(b"\xff\xd8"):
        return _jpeg_size(data)
    if _is_webp(data):
        return _webp_size(data)
    if data[4:12] in (b"ftypavif", b"ftypavis"):
        raise ValueError("AVIF pictures cannot be shown")
    raise ValueError("it is of a kind that cannot be shown")


def _is_webp(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _webp_size(data: bytes) -> tuple[int, int]:
    """https://developers.google.com/speed/webp/docs/riff_container"""
    kind, held = data[12:16], data[20:30]
    if len(held) == 10 and kind == b"VP8X":
        if held[0] & 0x02:
            raise ValueError("animated WebP pictures cannot be shown")
        return int.from_bytes(held[4:7], "little") + 1, int.from_bytes(held[7:10], "little") + 1
    if len(held) == 10 and kind == b"VP8 ":
        width, height = struct.unpack("<HH", held[6:10])
        if width & 0x3FFF and height & 0x3FFF:
            return width & 0x3FFF, height & 0x3FFF
    if len(held) >= 5 and kind == b"VP8L":
        bits = int.from_bytes(held[1:5], "little")
        return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
    raise ValueError("it does not say its size")


def _jpeg_size(data: bytes) -> tuple[int, int]:
    at = 2
    while at + 9 < len(data) and data[at] == 0xFF:
        kind = data[at + 1]
        if kind == 0xFF:  # filling
            at += 1
        elif 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return width, height
        else:
            at += 2 + struct.unpack(">H", data[at + 2 : at + 4])[0]
    raise ValueError("it does not say its size")
