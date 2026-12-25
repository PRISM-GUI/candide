"""Who last changed a line, and in which commit: `git blame` of a file as it is in the editor, saved or not."""

from __future__ import annotations

import concurrent.futures
import dataclasses
import pathlib
import subprocess
import threading
from dataclasses import dataclass

from candide.core.files import is_own_file, with_endings
from candide.plugins.git import Git
from candide.plugins.git_model import seconds

MOST_BYTES = 1_000_000  # of a file: git compares the whole of it with each older version
_SECONDS = 20.0
_MOST_KEPT = 500
_HOW = ("--porcelain", "--no-textconv")
_YOURS = "0" * 40


@dataclass(frozen=True)
class Blamed:
    """A line. An empty `sha`: it is not committed yet, and has no author."""

    line: int  # from 1
    sha: str
    author: str
    time: int
    subject: str


def parse_blame(raw: str) -> list[Blamed]:
    """A commit's facts come once, before the first of its lines; the line's own text follows a tab."""
    facts: dict[str, dict[str, str]] = {}
    lines, sha, number = [], "", 0
    for text in raw.split("\n"):
        if text.startswith("\t"):
            about = facts[sha]
            lines.append(
                Blamed(number, "", "", 0, "")
                if sha == _YOURS
                else Blamed(number, sha, about.get("author", ""), seconds(about.get("author-time", "0")), about.get("summary", ""))
            )
            sha = ""
        elif sha:
            key, _, value = text.partition(" ")
            facts[sha][key] = value
        elif text:
            sha, _old, now = text.split(" ")[:3]
            number = int(now)
            facts.setdefault(sha, {})
    return lines


class GitBlame:
    """One at a time, on a thread of its own: a new question ends the one that git still works on."""

    def __init__(self, git: Git):
        self._git = git
        self._worker = concurrent.futures.ThreadPoolExecutor(1, thread_name_prefix="candide-blame")
        self._lock = threading.Lock()
        self._asked = 0
        self._running: subprocess.Popen | None = None
        self._kept: dict[tuple, Blamed | None] = {}

    def line(self, path: str, text: str, line: int, commit: str) -> concurrent.futures.Future:
        """Of the file as `text`; None when git does not know. `commit`: anything that is another once HEAD moved."""
        self.cancel()
        with self._lock:
            asked = self._asked
        return self._worker.submit(self._line, asked, path, text, line, commit)

    def whole(self, path: str, text: str) -> concurrent.futures.Future:
        """Every line of the file as `text`; None when git does not know, or another question came."""
        self.cancel()
        with self._lock:
            asked = self._asked
        return self._worker.submit(self._whole, asked, path, text)

    def cancel(self) -> None:
        with self._lock:
            self._asked += 1
            if self._running is not None:
                self._running.kill()

    def stop(self) -> None:
        self.cancel()
        self._worker.shutdown(wait=True, cancel_futures=True)

    def _line(self, asked: int, path: str, text: str, line: int, commit: str) -> Blamed | None:
        key = (path, line, commit, hash(text))
        if key not in self._kept:
            raw = self._run(asked, blame_argv(path, line, line), _as_saved(self._git.root / path, text))
            if raw is None:
                return None  # another line is asked about, or it is no file of git's
            while len(self._kept) >= _MOST_KEPT:
                del self._kept[next(iter(self._kept))]
            self._kept[key] = next(iter(parse_blame(raw)), None)
        return self._kept[key]

    def _whole(self, asked: int, path: str, text: str) -> list[Blamed] | None:
        raw = self._run(asked, blame_argv(path), _as_saved(self._git.root / path, text))
        return parse_blame(raw) if raw is not None else None

    def _run(self, asked: int, argv: list[str], text: str) -> str | None:
        with self._lock:
            if asked != self._asked:
                return None
            process = self._running = self._git.start(argv)
        try:
            out, _ = process.communicate(text.encode(), timeout=_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return None
        finally:
            with self._lock:
                self._running = None
        return out.decode("utf-8", "replace") if process.returncode == 0 else None


def _as_saved(file: pathlib.Path, text: str) -> str:
    """The editor's lines all end in "\\n": those of a file from Windows would all read as changed."""
    try:
        return with_endings(file.read_bytes().decode("utf-8", "replace"), text)
    except OSError:
        return text


def blame_argv(path: str, first: int = 1, last: int | None = None) -> list[str]:
    lines = f"{int(first)}," if last is None else f"{int(first)},{int(last)}"
    """Of what is read on the standard input. `path` is taken as it is, not as a pattern."""
    return ["git", "blame", *_HOW, "--contents", "-", "-L", lines, "--", path]


def blame_lines(git: Git, path: str, first: int, last: int) -> list[dict]:
    """Of the project's file as it is on the disk."""
    if not is_own_file(git.root, path):
        raise ValueError(f"{path} is not a file of the project")
    data = (git.root / path).read_bytes()
    if len(data) > MOST_BYTES:
        raise ValueError(f"{path} is too large")
    count = data.count(b"\n") + (not data.endswith(b"\n") and bool(data))
    if not 1 <= first <= min(last, count):
        raise ValueError(f"{path} has {count} lines")
    code, out, err = git._run_bytes(blame_argv(path, first, min(last, count)), _SECONDS, given=data)
    if code != 0:
        raise RuntimeError(err.decode("utf-8", "replace").strip() or "git blame failed")
    return [dataclasses.asdict(line) for line in parse_blame(out.decode("utf-8", "replace"))]
