"""Find in files: the quick-open popup with a query starting with "%"."""

import pathlib
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

PREFIX = "%"
LIMIT = 200
_WIDTH = 100
MAX_BYTES = 2_000_000


@dataclass(frozen=True)
class Hit:
    path: str
    line: int  # 0-based, as PRISM's blocks
    byte: int  # UTF-8 offset of the match in its line
    text: str


def text_query(query: str) -> str | None:
    """The text searched for in `query`, or None when it searches something else."""
    return query[len(PREFIX) :] if query.startswith(PREFIX) else None


def find(texts: Iterable[tuple[str, str]], needle: str, limit: int = LIMIT) -> list[Hit]:
    """Lines holding `needle`, ignoring case, in the order given: one hit per line.

    simplify: plain substring only; add regex and whole-word options when asked for.
    """
    if not needle:
        return []
    # A regex, not line.lower().find: lowering can change a line's length ("İ"), and the
    # offset must point into the line as written.
    pattern = re.compile(re.escape(needle), re.IGNORECASE)
    hits: list[Hit] = []
    for path, text in texts:
        for number, line in enumerate(text.splitlines()):
            match = pattern.search(line)
            if match is None:
                continue
            hits.append(Hit(path, number, len(line[: match.start()].encode("utf-8")), line))
            if len(hits) >= limit:
                return hits
    return hits


def workspace_texts(
    root: pathlib.Path, files: Iterable[str], open_text: Callable[[str], str | None]
) -> Iterator[tuple[str, str]]:
    """Each file's text: the open buffer's (unsaved edits too), else the file's; binary files,
    files over MAX_BYTES and unreadable ones are skipped."""
    for path in files:
        text = open_text(path)
        if text is None:
            text = _read(root / path)
        if text is not None:
            yield path, text


def _read(path: pathlib.Path) -> str | None:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data:
        return None
    return data.decode("utf-8", errors="replace")


def hit_label(hit: Hit) -> str:
    text = hit.text.strip()
    if len(text) > _WIDTH:
        text = text[: _WIDTH - 1] + "…"
    return f"{hit.path}:{hit.line + 1}  {text}"
