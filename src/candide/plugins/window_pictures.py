"""What the window of a program looks like: PRISM draws it aside, writes its picture and ends when the environment asks it to
(PRISM_SCREENSHOT), so any program made with it can be looked at beside its code."""

from __future__ import annotations

import pathlib
import re
import subprocess
import tempfile
import threading
from collections import deque
from dataclasses import replace
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationError

from candide.core.core import Core
from candide.core.files import folder_in, read_regular
from candide.core.run_options import name_of_target
from candide.plugins.run import Program, RunPlugin, target_made_of

COMMAND = "run.window_picture"
NO_PICTURE = "It ended without a picture of its window: only a program made with PRISM (0.1.18 or later) draws one"
_MOST_SECONDS = 30.0  # PRISM itself waits five at most for a window that is never still
_LAST_LINES = 12
_MOST_NAME = 100
_LEAST, _MOST = 50, 10_000  # pixels, that PRISM takes
_MOST_LIST = 4_000_000  # bytes
_MOST_WIDGETS = 5_000
_PNG_HEAD = 24  # bytes: its width is the last but one of its first numbers
# One that does not know the first still ends by itself, and shows nothing.
_ASKED = {"PRISM_QUIT_AFTER_MS": "20000", "SDL_VIDEO_DRIVER": "offscreen"}


class _Widget(BaseModel):
    code: Annotated[str, Field(max_length=500)]
    x: Annotated[float, Field(ge=0, le=100_000)]
    y: Annotated[float, Field(ge=0, le=100_000)]
    width: Annotated[float, Field(ge=0, le=100_000)]
    height: Annotated[float, Field(ge=0, le=100_000)]


class _Widgets(BaseModel):
    """What PRISM writes beside the picture, in the window's units."""

    width: Annotated[float, Field(gt=0)]
    widgets: Annotated[list[_Widget], Field(max_length=_MOST_WIDGETS)]


class WindowPictures:
    def __init__(self, core: Core, run: RunPlugin):
        self._core, self._run = core, run
        self._one = threading.Lock()  # a program's picture is written over the one before
        self._aside = tempfile.TemporaryDirectory(prefix="candide-windows-", ignore_cleanup_errors=True)
        core.commands.command(COMMAND, mutating=True)(self.draw)

    def draw(self, program: str, width: int = 0, height: int = 0, theme: Literal["", "light", "dark"] = "") -> dict:
        """Build a program made with PRISM, run it without showing anything, and take a picture of its window once it is still:
        to see what the interface one writes looks like. `program`: a file's path, or `target:NAME`. `width`, `height` and `theme`: to see it otherwise than it
        opens, as in a narrow window (prism 0.1.18 or later). Gives `picture`, the path
        of a PNG to look at ("" when there is none), `widgets`: where each one is in it, in pixels, and what the code calls it ("Lab::rate", "Lab.rate"),
        those around others first, and `said`: what went wrong, or what the program wrote."""
        look = _look(width, height, theme)
        with self._one:
            started = self._program(program)
            return _none(started) if isinstance(started, str) else self._drawn(program, replace(started, env={**started.env, **look}))

    def _program(self, program: str) -> Program | str:
        if (target := name_of_target(program) or target_made_of(self._core, program)) is None:
            return self._run.program_of_file(program)
        started = self._run.ready(target)
        return started if isinstance(started, str) else self._run.as_wanted(program, started)

    def _drawn(self, name: str, program: Program) -> dict:
        picture = self._folder() / (re.sub(r"[^A-Za-z0-9._-]+", "_", name)[-_MOST_NAME:] + ".png")
        widgets = picture.with_suffix(".widgets")
        for old in (picture, widgets):
            old.unlink(missing_ok=True)
        lines: deque[str] = deque(maxlen=_LAST_LINES)
        asked = replace(program, env={**program.env, **_ASKED, "PRISM_SCREENSHOT": str(picture), "PRISM_SCREENSHOT_WIDGETS": str(widgets)})
        try:
            ended = self._run.watched(asked, lines.append, _MOST_SECONDS)
        except subprocess.TimeoutExpired:
            return _none(f"No picture of its window after {_MOST_SECONDS:.0f} seconds: it was stopped")
        said = "\n".join(lines).strip()
        if picture.is_file():
            return {"picture": str(picture), "widgets": _widgets(picture, widgets), "said": said}
        return _none(NO_PICTURE if ended == 0 and not said else f"{said}\n{_ending(ended)}".strip())

    def _folder(self) -> pathlib.Path:
        """In the project's own `.candide`, where an agent may read, when there is one."""
        return folder_in(self._core.persist_dir, "windows") or pathlib.Path(self._aside.name)


def _none(said: str) -> dict:
    return {"picture": "", "widgets": [], "said": said}


def _widgets(picture: pathlib.Path, listed: pathlib.Path) -> list[dict]:
    """In the picture's pixels, which are more than the window's units on some screens. None from an older PRISM."""
    try:
        found = _Widgets.model_validate_json(read_regular(listed, _MOST_LIST, allow_symlink=False))
        with picture.open("rb") as file:
            scale = int.from_bytes(file.read(_PNG_HEAD)[16:20], "big") / found.width
    except (OSError, ValidationError):
        return []
    return [
        {"code": each.code} | {side: round(getattr(each, side) * scale) for side in ("x", "y", "width", "height")}
        for each in found.widgets
    ]


def _look(width: int, height: int, theme: str) -> dict[str, str]:
    """What PRISM reads for its picture."""
    if (width or height) and not (_LEAST <= width <= _MOST and _LEAST <= height <= _MOST):
        raise ValueError(f"a window is {_LEAST} to {_MOST} pixels wide and high: {width} x {height} is not")
    if theme not in ("", "light", "dark"):
        raise ValueError(f"no theme named {theme!r}: light or dark")
    size = {"PRISM_SCREENSHOT_SIZE": f"{width}x{height}"} if width else {}
    return size | ({"PRISM_SCREENSHOT_THEME": theme} if theme else {})


def _ending(code: int | None) -> str:
    return "stopped" if code is None else f"It ended with code {code} and no picture of its window"
