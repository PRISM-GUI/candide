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

from candide.core.core import Core
from candide.core.files import folder_in
from candide.core.run_options import name_of_target
from candide.plugins.run import Program, RunPlugin, target_made_of

COMMAND = "run.window_picture"
NO_PICTURE = "It ended without a picture of its window: only a program made with PRISM (0.1.18 or later) draws one"
_MOST_SECONDS = 30.0  # PRISM itself waits five at most for a window that is never still
_LAST_LINES = 12
_MOST_NAME = 100
# One that does not know the first still ends by itself, and shows nothing.
_ASKED = {"PRISM_QUIT_AFTER_MS": "20000", "SDL_VIDEO_DRIVER": "offscreen"}


class WindowPictures:
    def __init__(self, core: Core, run: RunPlugin):
        self._core, self._run = core, run
        self._one = threading.Lock()  # a program's picture is written over the one before
        self._aside = tempfile.TemporaryDirectory(prefix="candide-windows-", ignore_cleanup_errors=True)
        core.commands.command(COMMAND, mutating=True)(self.draw)

    def draw(self, program: str) -> dict[str, str]:
        """Build a program made with PRISM, run it without showing anything, and take a picture of its window once it is still:
        to see what the interface one writes looks like. `program`: a file's path, or `target:NAME`. Gives `picture`, the path
        of a PNG to look at ("" when there is none), and `said`: what went wrong, or what the program wrote."""
        with self._one:
            started = self._program(program)
            return {"picture": "", "said": started} if isinstance(started, str) else self._drawn(program, started)

    def _program(self, program: str) -> Program | str:
        if (target := name_of_target(program) or target_made_of(self._core, program)) is None:
            return self._run.program_of_file(program)
        started = self._run.ready(target)
        return started if isinstance(started, str) else self._run.as_wanted(program, started)

    def _drawn(self, name: str, program: Program) -> dict[str, str]:
        picture = self._folder() / (re.sub(r"[^A-Za-z0-9._-]+", "_", name)[-_MOST_NAME:] + ".png")
        picture.unlink(missing_ok=True)
        lines: deque[str] = deque(maxlen=_LAST_LINES)
        asked = replace(program, env={**program.env, **_ASKED, "PRISM_SCREENSHOT": str(picture)})
        try:
            ended = self._run.watched(asked, lines.append, _MOST_SECONDS)
        except subprocess.TimeoutExpired:
            return {"picture": "", "said": f"No picture of its window after {_MOST_SECONDS:.0f} seconds: it was stopped"}
        said = "\n".join(lines).strip()
        if picture.is_file():
            return {"picture": str(picture), "said": said}
        return {"picture": "", "said": NO_PICTURE if ended == 0 and not said else f"{said}\n{_ending(ended)}".strip()}

    def _folder(self) -> pathlib.Path:
        """In the project's own `.candide`, where an agent may read, when there is one."""
        return folder_in(self._core.persist_dir, "windows") or pathlib.Path(self._aside.name)


def _ending(code: int | None) -> str:
    return "stopped" if code is None else f"It ended with code {code} and no picture of its window"
