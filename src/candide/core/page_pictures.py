"""The pictures a Markdown page names, from the project's folder or from the web.

Anybody writes a page, so: over https only, files of the project only, nothing large, and the pixels of a
picture are counted before it is decoded."""

from __future__ import annotations

import pathlib
import re
import struct
import urllib.parse
import urllib.request
from typing import NamedTuple

from candide.core.files import read_regular
from candide.core.svg_draw import draw_svg

_MOST_BYTES = 20 * 1024 * 1024
_MOST_PIXELS = 50_000_000
_SECONDS = 15
_GITHUB_PAGE = re.compile(r"(https://github\.com/[^/]+/[^/]+)/blob/")


class PageImage(NamedTuple):
    data: bytes  # a file PRISM reads
    scale: float  # its pixels per unit


def is_web(address: str) -> bool:
    return address.lower().startswith(("https://", "http://", "//"))


def load(address: str, page: pathlib.Path, root: pathlib.Path) -> PageImage:
    """`address` as written in the file `page` of the project `root`; OSError or ValueError when there is none to show."""
    data = _from_web(address) if is_web(address) else _from_project(address, page, root)
    head = data[:4096].lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith((b"<svg", b"<?xml", b"<!--", b"<!DOCTYPE svg")):
        return PageImage(*draw_svg(data))
    width, height = size_of(data)
    if width * height > _MOST_PIXELS:
        raise ValueError("it has too many pixels")
    return PageImage(data, 1.0)


def file_of(address: str, page: pathlib.Path, root: pathlib.Path) -> pathlib.Path:
    """The project's file at `address`, there or not; ValueError for one that is elsewhere."""
    path = urllib.parse.unquote(re.split(r"[?#]", address, maxsplit=1)[0])
    if not path or re.match(r"[A-Za-z][\w+.-]+:", path):
        raise ValueError("it is no file of the project")
    file = (root / path.lstrip("/") if path.startswith("/") else page.parent / path).resolve()  # "/": as GitHub reads it
    if not file.is_relative_to(root.resolve()):
        raise ValueError("it is outside the project")
    return file


def _from_project(address: str, page: pathlib.Path, root: pathlib.Path) -> bytes:
    return read_regular(file_of(address, page, root), _MOST_BYTES, allow_symlink=False)


class _OnlyHttps(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, address):
        if not address.lower().startswith("https://"):
            raise ValueError("it is not on a secure address")
        return super().redirect_request(request, file, code, message, headers, address)


def _from_web(address: str) -> bytes:
    address = f"https:{address}" if address.startswith("//") else address
    if not address.lower().startswith("https://"):
        raise ValueError("it is not on a secure address")
    address = _GITHUB_PAGE.sub(r"\1/raw/", address)  # the file, not the page that shows it
    request = urllib.request.Request(urllib.parse.quote(address, safe="%/:=&?~#+!$,;'@()*[]"), headers={"User-Agent": "Candide"})
    with urllib.request.build_opener(_OnlyHttps).open(request, timeout=_SECONDS) as answer:
        data = answer.read(_MOST_BYTES + 1)
    if len(data) > _MOST_BYTES:
        raise ValueError("it is too large")
    return data


def size_of(data: bytes) -> tuple[int, int]:
    """A PNG's, GIF's or JPEG's width and height, as its header says."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if data.startswith(b"\xff\xd8"):
        return _jpeg_size(data)
    raise ValueError("it is of a kind that cannot be shown")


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
