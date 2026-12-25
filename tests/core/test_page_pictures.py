import base64
import email.message
import io
import pathlib
import struct
import time
import urllib.request
import urllib.response

import prism
import pytest

from candide.core import page_pictures, svg_draw
from candide.core.page_pictures import PageImage, load, size_of

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><text x="2" y="15">Hi</text></svg>'
PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 30, 10)


def test_a_picture_of_the_project_is_found_from_the_page_or_from_the_root(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a b.png").write_bytes(PNG)
    page = tmp_path / "docs" / "page.md"
    for address in ("a%20b.png", "./a b.png?raw=true", "/docs/a%20b.png"):
        assert load(address, page, tmp_path) == PageImage(PNG, 1.0)


def test_nothing_outside_the_project_is_read(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "secret.png").write_bytes(PNG)
    (root / "link.png").symlink_to(tmp_path / "secret.png")
    for address in ("../secret.png", "link.png", "file:///etc/passwd", "data:image/png;base64,AA", "", "none.png"):
        with pytest.raises((OSError, ValueError)):
            load(address, root / "page.md", root)


def test_only_a_secure_address_is_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(page_pictures.urllib.request, "build_opener", lambda *_: pytest.fail("asked"))
    with pytest.raises(ValueError, match="secure"):
        load("http://example.org/a.png", tmp_path / "p.md", tmp_path)
    with pytest.raises(ValueError, match="secure"):
        page_pictures._OnlyAllowed(lambda _address: True).redirect_request(None, None, 302, "", {}, "http://127.0.0.1/a.png")


def test_the_size_comes_from_the_header_and_a_huge_picture_is_refused(tmp_path):
    assert size_of(PNG) == (30, 10)
    assert size_of(b"GIF89a" + struct.pack("<HH", 7, 5)) == (7, 5)
    jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xff\xc2\x00\x11\x08" + struct.pack(">HH", 11, 22) + b"\0" * 9
    assert size_of(jpeg) == (22, 11)
    for bad in (b"", b"\xff\xd8\xff\xe0\x00\x00", b"RIFF....WEBP", b"<html>"):
        with pytest.raises(ValueError):
            size_of(bad)
    (tmp_path / "bomb.png").write_bytes(PNG[:16] + struct.pack(">II", 60000, 60000))
    with pytest.raises(ValueError, match="pixels"):
        load("bomb.png", tmp_path / "p.md", tmp_path)


def test_an_svg_is_drawn_twice_as_large_with_its_text(tmp_path, monkeypatch):
    (tmp_path / "a.svg").write_bytes(b"\xef\xbb\xbf<?xml version='1.0'?>\n" + SVG)
    if not svg_draw.fonts_folder().is_dir():  # a PRISM built here, not its package
        fonts = pathlib.Path(prism.__file__).parents[3] / "assets" / "fonts"
        if not fonts.is_dir():
            pytest.skip("no font to draw with")
        monkeypatch.setattr(svg_draw, "fonts_folder", lambda: fonts)
    data, scale, _depth = load("a.svg", tmp_path / "p.md", tmp_path)
    assert (size_of(data), scale) == ((80, 40), 2)
    empty, _scale = svg_draw.draw_svg(SVG.replace(b">Hi<", b"><"))
    assert len(data) > len(empty)


@pytest.mark.parametrize(
    "attributes, size",
    [
        ('width="115mm" height="50mm"', (434.6, 189.0)),
        ('viewBox="0 0 30 10"', (30, 10)),
        ('width="60" viewBox="0,0,30,10"', (60, 20)),
        ('width="100%" height="100%" viewBox="0 0 30 10"', (30, 10)),
    ],
)
def test_an_svgs_size(attributes, size):
    assert svg_draw.size_of(f"<svg {attributes}>") == pytest.approx(size, abs=0.1)


def test_an_svg_that_is_none_or_enormous():
    for bad in (b"<svg/>", b"<svg width='-3' height='x'>", b"<svg width='9' height='9'><g></svg>"):
        with pytest.raises(ValueError):
            svg_draw.draw_svg(bad)
    data, scale = svg_draw.draw_svg(b"<svg xmlns='http://www.w3.org/2000/svg' width='100000' height='50000'/>")
    assert size_of(data) == (4096, 2048) and scale == pytest.approx(0.04096)


def test_an_svg_names_no_file_of_this_computer():
    svg = """<image href="/dev/zero"/><use xlink:href='#a'/><image x:href = "&#47;etc/x"/><image href="data:image/png;base64,A"/>"""
    assert svg_draw.without_references(svg) == """<image href=""/><use xlink:href='#a'/><image x:href = ""/><image href="data:image/png;base64,A"/>"""


def test_an_svg_too_heavy_is_given_up(monkeypatch):
    monkeypatch.setattr(svg_draw, "_SECONDS", 0.01)
    start = time.monotonic()
    with pytest.raises(ValueError, match="too long"):
        svg_draw.draw_svg(SVG)
    assert time.monotonic() - start < 5


WEBPS = [base64.b64decode(text) for text in (
    "UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA",  # lossy
    "UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==",  # lossless
    "UklGRkoAAABXRUJQVlA4WAoAAAAQAAAAAAAAAAAAQUxQSAwAAAARBxAR/Q9ERP8DAABWUDggGAAAABQBAJ0BKgEAAQAAAP4AAA3AAP7mtQAAAA==",
)]


@pytest.mark.parametrize("data", WEBPS)
def test_a_webp_is_made_a_png(tmp_path, data):
    (tmp_path / "a.webp").write_bytes(data)
    png, scale, _depth = load("a.webp", tmp_path / "p.md", tmp_path)
    assert png.startswith(b"\x89PNG") and (size_of(png), scale) == ((1, 1), 1.0)


def test_a_webps_colours_are_there(tmp_path):
    empty, _scale = svg_draw.draw_svg(b"<svg xmlns='http://www.w3.org/2000/svg' width='0.5' height='0.5'/>")
    png, _scale = svg_draw.draw_webp(WEBPS[0], 1, 1)
    assert png != empty


def test_a_webps_size_and_what_cannot_be_shown():
    extended = b"RIFF\0\0\0\0WEBPVP8X\x0a\0\0\0" + bytes([0x10, 0, 0, 0]) + (299).to_bytes(3, "little") + (199).to_bytes(3, "little")
    assert size_of(extended) == (300, 200)
    lossy = b"RIFF\0\0\0\0WEBPVP8 \0\0\0\0\0\0\0\x9d\x01\x2a" + struct.pack("<HH", 300 | 0x4000, 200)
    assert size_of(lossy) == (300, 200)
    lossless = b"RIFF\0\0\0\0WEBPVP8L\0\0\0\0\x2f" + (299 | 199 << 14).to_bytes(4, "little")
    assert size_of(lossless) == (300, 200)
    with pytest.raises(ValueError, match="animated"):
        size_of(extended[:20] + b"\x02" + extended[21:])
    with pytest.raises(ValueError, match="AVIF"):
        size_of(b"\0\0\0\x20ftypavif" + b"\0" * 20)


@pytest.mark.parametrize("address, there", [
    ("https://github.com/user-attachments/assets/1", True),
    ("//private-user-images.githubusercontent.com/1.png", True),
    ("https://example.org/a.png", False),
    ("https://github.com@example.org/a.png", False),
    ("https://example.org/github.com/a.png", False),
    ("https://fakegithubusercontent.com/a.png", False),
    ("https://[bad/a.png", False),
    ("github.com/a.png", False),
])
def test_whether_github_hosts_a_picture(address, there):
    assert page_pictures.is_on_github(address) is there


def test_the_places_of_an_address():
    text = "# T\n\U0001f600 ![x](a.png) ![x](data.png)\n<img src='a.png'>![](b/a.png)\n"
    assert page_pictures.places_of("a.png", text) == [(1, 8, 13), (2, 10, 15)]


@pytest.fixture
def web(monkeypatch):
    """Addresses and where each redirects to, a picture at the others; and what was asked."""
    redirects, asked, build = {}, [], urllib.request.build_opener

    class Fake(urllib.request.HTTPSHandler):
        def https_open(self, request):
            asked.append(request.full_url)
            headers = email.message.Message()
            if to := redirects.get(request.full_url):
                headers["Location"] = to
            answer = urllib.response.addinfourl(io.BytesIO(PNG), headers, request.full_url, 302 if to else 200)
            answer.msg = "Found"
            return answer

    monkeypatch.setattr(page_pictures.urllib.request, "build_opener", lambda *handlers: build(*handlers, Fake))
    return redirects, asked


ATTACHED = "https://github.com/user-attachments/assets/1"


def test_a_picture_github_hosts_comes_from_its_storage(tmp_path, web):
    redirects, asked = web
    stored = "https://github-production-user-asset-6210df.s3.amazonaws.com/1.png?X-Amz-Signature=a"
    redirects[ATTACHED] = stored
    assert load(ATTACHED, tmp_path / "p.md", tmp_path, page_pictures.is_on_github) == PageImage(PNG, 1.0)
    assert asked == [ATTACHED, stored]


@pytest.mark.parametrize("elsewhere", [
    "https://example.org/a.png", "https://other.s3.amazonaws.com/a.png", "https://github.com.example.org/a.png",
    "https://x.github-production-user-asset-6210df.s3.amazonaws.com/a.png", "http://github.com/a.png",
])
def test_a_redirect_that_leaves_github_is_not_followed(tmp_path, web, elsewhere):
    redirects, asked = web
    between = "https://raw.githubusercontent.com/a.png"
    redirects.update({ATTACHED: between, between: elsewhere})
    with pytest.raises(ValueError):
        load(ATTACHED, tmp_path / "p.md", tmp_path, page_pictures.is_on_github)
    assert asked == [ATTACHED, between]


def test_an_address_not_allowed_is_not_asked(tmp_path, web):
    with pytest.raises(ValueError):
        load("https://example.org/a.png", tmp_path / "p.md", tmp_path, page_pictures.is_on_github)
    assert web[1] == []


@pytest.mark.parametrize("address", ["%5C%5Chost%5Cshare%5Cx.png", "/%5C%5Chost%5Cshare%5Cx.png", "a/..%5C%5Chost%5Cx.png", "C:/x.png", "/C:/x.png"])
def test_an_address_of_another_machine_or_drive_is_refused_before_the_disk_is_asked(tmp_path, monkeypatch, address):
    monkeypatch.setattr(pathlib.Path, "resolve", lambda *_: pytest.fail("the disk was asked"))
    with pytest.raises(ValueError, match="no file of the project"):
        page_pictures.file_of(address, tmp_path / "a.md", tmp_path)


def test_an_address_is_told_as_it_is_asked_for():
    assert page_pictures.asked_as("https://a.org/x\u202egnp.é?q=1&b") == "https://a.org/x%E2%80%AEgnp.%C3%A9?q=1&b"
    assert page_pictures.asked_as("//a.org/x.png") == "https://a.org/x.png"
    for address in ("http://a.org/x.png", "a.png", "file:///etc/passwd", "https:///x.png", "https://[x/y.png"):
        assert page_pictures.asked_as(address) is None
    assert page_pictures.host_of("https://github.com@evil.org/x.png") == "evil.org"


def test_a_picture_picked_by_its_address_is_not_sent_on_to_another_host():
    allowed = page_pictures.same_place("https://a.org/x.png")
    assert allowed("https://a.org/y.png") and not allowed("https://b.org/x.png")
    of_github = page_pictures.same_place("https://github.com/a/b/raw/main/x.png")
    assert of_github("https://raw.githubusercontent.com/a/b/main/x.png") and not of_github("https://b.org/x.png")


def test_a_file_of_the_project_is_found_by_its_whole_path(tmp_path):
    root = tmp_path / "project"
    (root / "out").mkdir(parents=True)
    (root / "out" / "a b.png").write_bytes(PNG)
    (tmp_path / "secret.png").write_bytes(PNG)
    assert load(page_pictures.in_project(str(root / "out" / "a b.png"), root), root / "chat", root) == PageImage(PNG, 1.0)
    for outside in (str(tmp_path / "secret.png"), str(root / ".." / "secret.png")):
        with pytest.raises((OSError, ValueError)):
            load(page_pictures.in_project(outside, root), root / "chat", root)
