"""An SVG drawn as a PNG, in a program of its own: resvg keeps Python's lock while it draws, so a heavy
file would freeze the window, and a file from the web may be made to be heavy.

`python -m candide.core.svg_draw` reads the SVG on its input and writes the PNG on its output."""

from __future__ import annotations

import base64
import pathlib
import re
import subprocess
import sys

SCALE = 2  # pixels per unit: sharp on a dense screen
_LONGEST = 4096  # of a side, in pixels
_SECONDS = 10
_DPI = 96  # what a browser counts for an inch: sizes in mm are worth nothing without
_REFERENCE = re.compile(r"""([\w:.-]*href\s*=\s*)(["'])(?!#|data:)[^"']*\2""")
_ROOT = re.compile(r"<(?:[\w.-]+:)?svg\b[^>]*>")
_UNITS = {"": 1, "px": 1, "pt": 96 / 72, "pc": 16, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4}


def draw_svg(svg: bytes, longest: int = _LONGEST) -> tuple[bytes, float]:
    """The PNG, no side of more than `longest` pixels, and its pixels per unit; ValueError when it cannot be drawn."""
    text = svg.decode("utf-8", errors="replace")
    width, height = size_of(text)
    scale = min(SCALE, longest / max(width, height))
    return _drawn(without_references(text), width, height, scale), scale


def draw_webp(data: bytes, width: int, height: int) -> tuple[bytes, float]:
    """The same for a WebP picture, which resvg reads and PRISM does not."""
    scale = min(1.0, _LONGEST / max(width, height))
    held = base64.b64encode(data).decode()
    sides = f'width="{width}" height="{height}"'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" {sides}><image {sides} href="data:image/webp;base64,{held}"/></svg>'
    return _drawn(svg, width, height, scale), scale


def _drawn(svg: str, width: float, height: float, scale: float) -> bytes:
    sides = [str(_pixels(side, scale)) for side in (width, height)]
    command = [sys.executable, "-P", "-m", "candide.core.svg_draw", *sides, str(fonts_folder())]
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    try:
        done = subprocess.run(command, input=svg.encode(), capture_output=True, timeout=_SECONDS, **flags)
    except subprocess.TimeoutExpired:
        raise ValueError("it takes too long to draw") from None
    if done.returncode != 0:
        raise ValueError((done.stderr.decode(errors="replace").strip().splitlines() or ["resvg stopped"])[-1])
    return done.stdout


def fonts_folder() -> pathlib.Path:
    """The fonts PRISM's package brings: a text whose font this computer has not is drawn in them, not left out."""
    import prism  # not at the top: the program that draws has no use for it, and starts faster

    return pathlib.Path(prism.__file__).parent / "fonts"


def _pixels(side: float, scale: float) -> int:
    return max(1, round(side * scale))


def without_references(svg: str) -> str:
    """Only what the file itself holds is drawn: one from the web does not name files of this computer."""
    return _REFERENCE.sub(r"\1\2\2", svg)


def size_of(svg: str) -> tuple[float, float]:
    root = _ROOT.search(svg)
    if root is None:
        raise ValueError("it is not an SVG")
    width, height = (_length(root.group(), name) for name in ("width", "height"))
    box = re.search(r"""\bviewBox\s*=\s*["']([^"']*)""", root.group())
    sides = [_number(side) for side in re.split(r"[\s,]+", box.group(1).strip())[2:4]] if box else []
    if len(sides) == 2 and all(sides):
        if width and not height:
            height = width * sides[1] / sides[0]
        elif not width:
            width, height = (height * sides[0] / sides[1], height) if height else (sides[0], sides[1])
    if not width or not height:
        raise ValueError("it does not say its size")
    return width, height


def _length(tag: str, name: str) -> float:
    found = re.search(rf"""\s{name}\s*=\s*["']\s*([\d.]+(?:[eE][+-]?\d+)?)\s*([a-z]*)\s*["']""", tag)
    return _number(found.group(1)) * _UNITS.get(found.group(2), 0) if found else 0.0


def _number(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        return 0.0
    return value if 0 < value < 1e6 else 0.0


def main() -> None:
    import resvg_py

    width, height = map(int, sys.argv[1:3])
    fonts = pathlib.Path(sys.argv[3])
    families = {f"{kind}_family": "Noto Sans" for kind in ("font", "serif", "sans_serif", "cursive", "fantasy")}
    families["monospace_family"] = "JetBrainsMono Nerd Font"
    ours = {"font_dirs": [str(fonts)], **families} if fonts.is_dir() else {}
    svg = sys.stdin.buffer.read().decode()
    sys.stdout.buffer.write(resvg_py.svg_to_bytes(svg_string=svg, width=width, height=height, dpi=_DPI, **ours))


if __name__ == "__main__":
    main()
