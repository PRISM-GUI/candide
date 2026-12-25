"""Two files of the project side by side as a diff: chosen in the Files panel, or the shown one against another."""

from __future__ import annotations

import functools
import pathlib
from concurrent.futures import Future, ThreadPoolExecutor

from candide.agents.diffs import unified
from candide.core.files import read_regular

_MOST_BYTES = 2_000_000  # simplify: Python's diff takes minutes on more; git's own reads any size, but no unsaved text


class FileComparison:
    """Held by the window, `w`. UI thread, but where it is said."""

    def __init__(self, window):
        self.w = window
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="candide-compare")

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)

    def ask(self, path: str | None) -> None:
        """What to compare `path` with, in the quick list: first the files open in tabs, then those with the same name."""
        if path is None or path in self.w._library:
            self.w.status.value = "Open a file of the project to compare it"
            return
        name = pathlib.PurePosixPath(path).name
        opened = set(self.w._documents)
        others = [other for other in self.w.core.workspace.files() if other != path]
        others.sort(key=lambda other: (other not in opened, pathlib.PurePosixPath(other).name != name, other))
        self.w.status.value = f"Compare {path} with\u2026"
        self.w._choose(others, functools.partial(self.open, path))

    def open(self, old: str, new: str) -> None:
        """A tab with what changes from `old` to `new`: their text in the editor, saved or not."""
        root = self.w.core.workspace.root
        texts = [self.w._documents[path].text if path in self.w._documents else None for path in (old, new)]
        future = self._worker.submit(_difference, root, (old, new), texts)
        future.add_done_callback(lambda done: self.w._post(lambda: self._show(old, new, done)))

    def _show(self, old: str, new: str, done: Future) -> None:
        if done.cancelled():
            return
        if (error := done.exception()) is not None:
            self.w.status.value = f"Not compared: {error}"
        elif not done.result():
            self.w.status.value = f"{old} and {new} are the same"
        else:
            self.w._git.show_text_diff(f"{old} \u2192 {new}", done.result())
            self.w.status.value = f"\u2212 {old}, + {new}"


def _difference(root: pathlib.Path, paths: tuple[str, str], texts: list[str | None]) -> str:  # worker thread
    old, new = (_text(root / path, path) if text is None else text for path, text in zip(paths, texts))
    return unified(paths[0], old, new, paths[1])


def _text(file: pathlib.Path, path: str) -> str:
    data = read_regular(file, _MOST_BYTES, allow_symlink=True)
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not a text file") from None
