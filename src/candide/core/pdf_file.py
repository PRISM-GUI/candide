"""PDF files, read and drawn by PDFium in a program of its own: a page may take seconds, and a file from elsewhere is read by nothing
that holds the user's work. Places are in points, from the left top of the page as it is seen.

`python -m candide.core.pdf_file FILE QUESTION` answers on its output: a line of JSON for each thing found; when it draws, a page's
line is followed by its pixels. The file's password, if it has one, comes on its input: other users can read a command line."""

from __future__ import annotations

import contextlib
import json
import pathlib
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from typing import BinaryIO, NamedTuple

_SECONDS = 30
_MOST_FOUND = 2000
_MOST_PAGES = 20_000
_MOST_LETTERS = 50_000  # of a page
_FINE = 100  # PDFium's places on a picture are whole numbers: parts of a point
_LONGEST = 8192  # of a page's side, in pixels
_LOCKED = 3  # what the program ends with
_PAGE_OF_DOCUMENT, _WEB_ADDRESS = 1, 3  # kinds of action (fpdf_doc.h)

Box = tuple[float, float, float, float]  # x, y, width, height
Letter = tuple[float, float, float, float, str]


class PdfError(ValueError):
    """The message says why the file cannot be read."""


class PdfLocked(PdfError):
    """It asks for a password, or for another one."""


class Chapter(NamedTuple):
    title: str
    level: int
    page: int
    y: float


class Contents(NamedTuple):
    sizes: list[tuple[float, float]]
    chapters: list[Chapter]


class Found(NamedTuple):
    page: int
    boxes: list[Box]


class Page(NamedTuple):
    """A page as it is drawn."""

    number: int
    rgba: bytes
    width: int  # in pixels
    height: int
    letters: list[Letter]


class Link(NamedTuple):
    page: int | None  # of this file
    y: float
    address: str  # else, of the web


def contents(path: pathlib.Path, password: str = "") -> Contents:
    said = _answers(path, {"ask": "contents"}, password)[0]
    return Contents([(w, h) for w, h in said["sizes"]], [Chapter(*each) for each in said["chapters"]])


def find(path: pathlib.Path, text: str, password: str = "") -> list[Found]:
    return [Found(each["page"], [tuple(box) for box in each["boxes"]]) for each in _answers(path, {"ask": "find", "text": text}, password)]


def text_of(path: pathlib.Path, pages: Sequence[int], password: str = "") -> str:
    return "\n\n".join(each["text"] for each in _answers(path, {"ask": "text", "pages": list(pages)}, password))


def link_at(path: pathlib.Path, page: int, x: float, y: float, password: str = "") -> Link | None:
    said = _answers(path, {"ask": "link", "page": page, "x": x, "y": y}, password)
    return Link(**said[0]) if said else None


class Drawing:
    """Pages being drawn, each told to `drawn` on the thread that runs it, until `stop`."""

    def __init__(self, path: pathlib.Path, pages: Sequence[int], scale: float, password: str = ""):
        self._password = password
        self._program = subprocess.Popen(_command(path, {"ask": "draw", "pages": list(pages), "scale": scale}), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_quiet())

    def stop(self) -> None:
        self._program.kill()

    def run(self, drawn: Callable[[Page], None]) -> None:
        with self._program as program:
            with contextlib.suppress(OSError):  # stopped already
                program.stdin.write(self._password.encode())
                program.stdin.close()
            while line := program.stdout.readline():
                number, width, height, letters = json.loads(line)
                if len(rgba := program.stdout.read(4 * width * height)) == 4 * width * height:
                    drawn(Page(number, rgba, width, height, [tuple(each) for each in letters]))


def _command(path: pathlib.Path, question: dict) -> list[str]:
    return [sys.executable, "-P", "-m", "candide.core.pdf_file", str(path), json.dumps(question)]


def _quiet() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def _answers(path: pathlib.Path, question: dict, password: str) -> list[dict]:
    try:
        done = subprocess.run(_command(path, question), input=password.encode(), capture_output=True, timeout=_SECONDS, **_quiet())
    except subprocess.TimeoutExpired:
        raise PdfError("it takes too long to read") from None
    if done.returncode == _LOCKED:
        raise PdfLocked("this is not its password" if password else "it asks for a password")
    if done.returncode != 0:
        raise PdfError((done.stderr.decode(errors="replace").strip().splitlines() or ["the reader stopped"])[-1])
    return [json.loads(line) for line in done.stdout.decode().splitlines()]


# In the program of its own


def _contents(document) -> Iterator[dict]:
    count = min(len(document), _MOST_PAGES)
    chapters = []
    for each in document.get_toc():
        if (to := each.get_dest()) is not None and (page := to.get_index()) is not None and page < count:
            chapters.append((each.get_title(), each.level, page, _top_of(document[page], to)))
    yield {"sizes": [document[page].get_size() for page in range(count)], "chapters": chapters}


def _find(document, text: str) -> Iterator[dict]:
    left = _MOST_FOUND
    for number, page in enumerate(document):
        words = page.get_textpage()
        search = words.search(text)
        while left and (at := search.get_next()) is not None:
            left -= 1
            yield {"page": number, "boxes": [_seen(page, *words.get_rect(n)) for n in range(words.count_rects(*at))]}


def _text(document, pages: list[int]) -> Iterator[dict]:
    for page in pages:
        yield {"text": document[page].get_textpage().get_text_range()}


def _link(document, page: int, x: float, y: float) -> Iterator[dict]:
    import ctypes

    import pypdfium2.raw as pdfium

    shown = document[page]
    width, height = shown.get_size()
    px, py = ctypes.c_double(), ctypes.c_double()
    pdfium.FPDF_DeviceToPage(shown, 0, 0, round(width * _FINE), round(height * _FINE), 0, round(x * _FINE), round(y * _FINE), px, py)
    link = pdfium.FPDFLink_GetLinkAtPoint(shown, px, py)
    if not link:
        return
    action = pdfium.FPDFLink_GetAction(link)
    if action and pdfium.FPDFAction_GetType(action) == _WEB_ADDRESS:
        size = pdfium.FPDFAction_GetURIPath(document, action, None, 0)
        held = ctypes.create_string_buffer(size)
        pdfium.FPDFAction_GetURIPath(document, action, held, size)
        yield {"page": None, "y": 0.0, "address": held.value.decode("utf-8", errors="replace")}
        return
    to = pdfium.FPDFLink_GetDest(document, link)
    if not to and action and pdfium.FPDFAction_GetType(action) == _PAGE_OF_DOCUMENT:
        to = pdfium.FPDFAction_GetDest(document, action)
    if to and 0 <= (number := pdfium.FPDFDest_GetDestPageIndex(document, to)) < len(document):
        import pypdfium2

        yield {"page": number, "y": _top_of(document[number], pypdfium2.PdfDest(to, document)), "address": ""}


def _draw(document, pages: list[int], scale: float) -> Iterator[tuple[list, bytes]]:
    for number in pages:
        page = document[number]
        fits = min(scale, _LONGEST / max(page.get_size()))
        bitmap = page.render(scale=fits, rev_byteorder=True, prefer_bgrx=True)
        yield [number, bitmap.width, bitmap.height, _letters(page)], _rows(bitmap)


def _letters(page) -> list[Letter]:
    """What separates two of them is said to be of the one before."""
    import pypdfium2.raw as pdfium

    words, found = page.get_textpage(), []
    for n in range(min(words.count_chars(), _MOST_LETTERS)):
        said = chr(pdfium.FPDFText_GetUnicode(words, n))
        if found and (said.isspace() or 0xDC00 <= ord(said) < 0xE000):  # or the second half of a letter
            found[-1][4] += "" if said == "\r" else said
        elif said.isprintable() or 0xD800 <= ord(said) < 0xDC00:
            found.append([*_seen(page, *words.get_charbox(n, loose=True)), said])
    return [(*box, said.encode("utf-16", "surrogatepass").decode("utf-16", "replace")) for *box, said in found]


def _rows(bitmap) -> bytes:
    data, row = bytes(bitmap.buffer), 4 * bitmap.width
    pixels = data if bitmap.stride == row else b"".join(data[at : at + row] for at in range(0, bitmap.height * bitmap.stride, bitmap.stride))
    opaque = bytearray(pixels)
    opaque[3::4] = b"\xff" * (len(opaque) // 4)  # PDFium leaves this byte as it is
    return bytes(opaque)


def _seen(page, left: float, bottom: float, right: float, top: float) -> Box:
    (x0, y0), (x1, y1) = _on_screen(page, left, top), _on_screen(page, right, bottom)
    return min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)


def _on_screen(page, x: float, y: float) -> tuple[float, float]:
    """A PDF counts from the bottom, and a page may be turned or cut."""
    import ctypes

    import pypdfium2.raw as pdfium

    width, height = page.get_size()
    sx, sy = ctypes.c_int(), ctypes.c_int()
    pdfium.FPDF_PageToDevice(page, 0, 0, round(width * _FINE), round(height * _FINE), 0, x, y, sx, sy)
    return sx.value / _FINE, sy.value / _FINE


def _top_of(page, to) -> float:
    import pypdfium2.raw as pdfium

    mode, place = to.get_view()
    at = {pdfium.PDFDEST_VIEW_XYZ: 1, pdfium.PDFDEST_VIEW_FITH: 0, pdfium.PDFDEST_VIEW_FITBH: 0, pdfium.PDFDEST_VIEW_FITR: 3}.get(mode)
    if at is None or at >= len(place) or place[at] is None:
        return 0.0
    return max(0.0, _on_screen(page, 0.0, place[at])[1])


def _answer(document, question: dict, out: BinaryIO) -> None:
    ask = question.pop("ask")
    if ask == "draw":
        for said, pixels in _draw(document, **question):
            out.write(json.dumps(said).encode() + b"\n")
            out.write(pixels)
            out.flush()
        return
    for said in {"contents": _contents, "find": _find, "text": _text, "link": _link}[ask](document, **question):
        out.write(json.dumps(said).encode() + b"\n")


def main() -> None:
    import pypdfium2

    path, question = sys.argv[1:]
    try:
        document = pypdfium2.PdfDocument(path, password=sys.stdin.buffer.read().decode() or None)
    except pypdfium2.PdfiumError as error:
        sys.exit(_LOCKED if "assword" in str(error) else f"it is not a PDF that can be read ({error})")
    _answer(document, json.loads(question), sys.stdout.buffer)


if __name__ == "__main__":
    main()
