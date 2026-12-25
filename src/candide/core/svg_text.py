"""The text of an SVG that PRISM made, put where PRISM draws it whatever font the reader has.

PRISM places a text by its top and names Noto Sans. A viewer without that font takes another one, wider or
narrower, and viewers do not agree on where a top is. So each text gets its baseline, and its width in Noto Sans
as its `textLength`: the letters are another font's, the room they take is not."""

from __future__ import annotations

import html
import itertools
import re

_ASCENT, _DESCENT = 1.069, 0.293  # Noto Sans's, for a size of 1
_TEXT = re.compile(r"<text\b([^>]*)>([^<]*)</text>")
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_ATTRIBUTE = re.compile(r'([\w:-]+)="([^"]*)"')
_BASELINES = {"hanging": _ASCENT, "central": (_ASCENT - _DESCENT) / 2}  # from the y of each to the baseline


def steady(svg: str) -> str:
    """`svg` with every text's baseline and width said, and without the characters no XML may hold."""
    return _TEXT.sub(_pinned, _NOT_XML.sub("", svg))


def _pinned(found: re.Match) -> str:
    attributes, text = dict(_ATTRIBUTE.findall(found[1])), found[2]
    size = float(attributes["font-size"])
    down = _BASELINES.get(attributes.pop("dominant-baseline", ""), 0.0)
    attributes["y"] = f"{float(attributes['y']) + down * size:g}"
    return _text_tag(html.unescape(text), attributes, size, bold=attributes.get("font-weight") == "bold")


def _text_tag(text: str, attributes: dict[str, str], size: float, *, bold: bool = False) -> str:
    """`text` as wide as in Noto Sans, at the baseline `attributes` tell."""
    if width := text_width(text, size, bold=bold):
        attributes = {**attributes, "textLength": f"{width:.1f}", "lengthAdjust": "spacingAndGlyphs"}
    said = " ".join(f'{name}="{html.escape(value)}"' for name, value in attributes.items())
    return f"<text {said}>{html.escape(text)}</text>"


def text_width(text: str, size: float, *, bold: bool = False) -> float:
    widths, other = (_BOLD, 589) if bold else (_REGULAR, 600)
    return sum(widths.get(letter, other) for letter in text) * size / 1000


def is_measured(text: str) -> bool:
    """Whether PRISM's own face, the one its pictures are drawn in, has all the letters of `text`."""
    return all(letter in _REGULAR or letter.isspace() for letter in text)


_LETTERS = [
    chr(code)
    for code in itertools.chain(range(0x20, 0x7F), range(0xA0, 0x100), (0x2013, 0x2014), range(0x2018, 0x201E), (0x2022, 0x2026, 0x20AC))
]


def _widths(numbers: str) -> dict[str, int]:
    return dict(zip(_LETTERS, map(int, numbers.split()), strict=True))


# The advance of each letter in PRISM's embedded faces (assets/fonts/embedded), in thousandths of the size.
_REGULAR = _widths("""
260 269 408 646 572 831 732 225 300 300 551 572 268 322 268 372 572 572 572 572 572 572 572 572 572 572 268 268 572
572 572 434 899 639 650 632 730 556 519 728 741 339 273 619 524 907 760 781 605 781 622 549 556 731 600 930 586 566
572 329 372 329 572 444 281 561 615 480 615 564 344 615 618 258 258 534 258 935 618 605 615 615 413 479 361 618 508
786 529 510 470 380 551 380 572 260 269 572 572 572 572 551 513 580 832 357 509 572 322 832 500 428 572 350 350 281
623 655 268 225 350 376 509 745 771 781 434 639 639 639 639 639 639 881 632 556 556 556 556 339 339 339 339 730 760
781 781 781 781 781 572 781 731 731 731 731 566 605 631 561 561 561 561 561 561 864 480 564 564 564 564 258 258 258
258 605 618 605 605 605 605 605 572 605 618 618 618 618 510 615 510 500 1000 175 175 250 175 359 359 376 791 572
""")
_BOLD = _widths("""
260 282 479 646 572 902 750 266 339 339 542 572 285 320 281 415 572 572 572 572 572 572 572 572 572 572 281 285 572
572 572 477 898 692 665 642 732 560 549 724 765 389 331 664 559 943 813 791 621 791 656 551 577 756 650 967 670 626
579 331 415 331 572 411 365 599 632 516 632 597 387 632 650 299 298 620 298 975 650 625 632 632 447 502 434 650 571
856 578 571 493 394 551 394 572 260 286 572 572 568 572 551 486 593 832 381 614 572 320 832 500 424 572 379 380 365
653 648 281 263 380 386 614 830 874 845 477 692 692 692 692 692 692 952 642 560 560 560 560 389 389 389 389 732 805
791 791 791 791 791 572 791 756 756 756 756 626 628 704 599 599 599 599 599 599 917 516 597 597 597 597 299 299 299
299 627 650 625 625 625 625 625 572 619 650 650 650 650 571 632 571 500 1000 217 217 286 217 445 445 376 855 572
""")
