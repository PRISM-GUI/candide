"""Two files of the project side by side as a diff: chosen in the Files panel, or the shown one against another."""

from __future__ import annotations

import functools
import pathlib
from concurrent.futures import Future, ThreadPoolExecutor

import prism

from candide.agents.diffs import unified
from candide.core.files import read_regular
from candide.core.text_edits import between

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
        self.w._choose(others, functools.partial(self.open, path), f"Compare {path} with which file?")

    def open(self, old: str, new: str) -> None:
        """A tab with what changes from `old` to `new`: their text in the editor, saved or not."""
        self._compare((old, new), [self.w._documents[path].text if path in self.w._documents else None for path in (old, new)])

    def with_clipboard(self) -> None:
        """What changes from the text on the clipboard to the selection, or to the whole file when nothing is selected."""
        path = self.w._path
        document = self.w._documents.get(path)
        if document is None:
            self.w.status.value = "Open a file to compare it"
            return
        start, end = sorted(document.selection)
        ours = _whole(document.text if start == end else between(document.text.split("\n"), start, end))
        name = path if start == end else f"{path}, {_lines(start, end)}"
        prism.read_clipboard(lambda text: self._against_clipboard(text, name, ours))

    def _against_clipboard(self, text: str, name: str, ours: str) -> None:
        if not text:
            self.w.status.value = "There is no text on the clipboard"
            return
        self._compare(("the clipboard", name), [_whole(text), ours])

    def _compare(self, names: tuple[str, str], texts: list[str | None]) -> None:
        old, new = names
        future = self._worker.submit(_difference, self.w.core.workspace.root, names, texts)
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


def _lines(start: tuple[int, int], end: tuple[int, int]) -> str:
    """Without the line whose start is all that the selection reaches."""
    first, last = start[0] + 1, max(start[0] + 1, end[0] + (end[1] > 0))
    return f"lines {first} to {last}" if last > first else f"line {first}"


def _whole(text: str) -> str:
    """With an end to its last line, so that this alone is no difference."""
    return text.replace("\r\n", "\n").rstrip("\n") + "\n"


def _text(file: pathlib.Path, path: str) -> str:
    data = read_regular(file, _MOST_BYTES, allow_symlink=True)
    try:
        return data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not a text file") from None
